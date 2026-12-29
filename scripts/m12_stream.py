"""透過原生協議重跑 M12-A02、A03 及 A05 無視窗診斷。"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import subprocess
import time
import uuid
from pathlib import Path


def dump(row):
    return json.dumps(row, ensure_ascii=False, separators=(",", ":"))


def record(path, row):
    with path.open("a", encoding="utf-8") as out:
        out.write(dump(row) + "\n")


def stats(rows):
    values = sorted(rows)
    res = {f"p{p}": values[math.ceil(len(values) * p / 100) - 1] for p in (50, 95, 99)}
    run = longest = 0
    for x in rows:
        run = run + 1 if x > 2 else 0
        longest = max(longest, run)
    return dict(res, n=len(rows), maximum=max(values), over_2_ms=sum(x > 2 for x in rows), longest=longest)


class Trial:
    def __init__(self, exe, directory):
        self.exe, self.directory = exe.resolve(), directory.resolve()
        self.root = self.directory / "artifacts"
        self.root.mkdir(parents=True, exist_ok=False)
        self.world = "coastal"
        self.report = {}
        manifest = dict(run_id=directory.name, program=str(self.exe), processor=platform.processor(),
                        os=platform.platform(), sha256=hashlib.sha256(self.exe.read_bytes()).hexdigest(),
                        world_id=self.world, seed=42, step="1/60", test="headless-native",
                        cases=["M12-A02", "M12-A03", "M12-A05"])
        (directory / "manifest.json").write_text(dump(manifest), encoding="utf-8")

    def call(self, op, target=None, **kwargs):
        q = dict(protocol="1.0", request_id=uuid.uuid4().hex, operation="game." + op,
                 targets=[target or self.world], parameters=kwargs)
        r = subprocess.run([self.exe, "--root", self.root], input=dump(q) + "\n",
                           encoding="utf-8", capture_output=True)
        out = json.loads(r.stdout)
        record(self.directory / "requests.jsonl", dict(request=q, response=out, code=r.returncode))
        if r.returncode or not out["success"]:
            raise RuntimeError(out)
        return out["result"]

    def create(self):
        return self.call("runtime.create", fixture="counter", seed=42)["items"][0]["instance_id"]

    def stream(self, instance, tick, *sources, **options):
        return self.call("world.stream", instance, tick=tick, sources=sources, **options)

    def build(self, **region):
        plan = self.call("world.plan", workers=8, **region)
        assert not plan["conflicts"], plan["conflicts"]
        return self.call("world.build", plan_id=plan["plan_id"])["revision"]

    @staticmethod
    def collision_pair(x):
        return [dict(entity_id="rider", position=[x - .25, 32, 2], velocity_mps=[60, 0, 0],
                     mode="dynamic", shape=dict(kind="sphere", radius_m=.25)),
                dict(entity_id="block", position=[x + 1, 32, 2], mode="static",
                     shape=dict(kind="sphere", radius_m=.25))]

    def crossing(self):
        errors, seams = [], []
        for x in (0, 10**9, -10**9):
            camera = [x - .25, 32, 2]
            curve = [camera, [x + .5, 32, 2], [x + .5, 33, 2], [x - .25, 33, 2]]
            grid = x // 256
            cells = [f"{grid - 1},0", f"{grid},0"]
            views = []
            for origin in (camera, curve[2]):
                data = self.call("world.inspect", origin=origin, positions=curve, cells=cells)
                views.append([s["relative"] for s in data["positions"]])
                parts = {c["cell_id"]: c for c in data["cells"]}
                east = parts[cells[0]]["edges"]["east"]
                west = parts[cells[1]]["edges"]["west"]
                assert east == west and "road" in east["content"]
                for expected, actual in zip(curve, views[-1], strict=True):
                    errors.append(math.dist([end - start for end, start in zip(expected, origin)], actual))
                left, right = [next(e for e in parts[c]["entities"] if e["kind"] == "road") for c in cells]
                seams.append(math.dist([left["local"][0] + left["half_extent"][0] - 256,
                                        *left["local"][1:]],
                                       [right["local"][0] - right["half_extent"][0],
                                        *right["local"][1:]]))
            assert max(errors) <= .001 and max(seams) <= .001, (errors, seams)
            bodies = self.collision_pair(x)
            instance = self.create()
            result = self.stream(instance, 1, dict(source_id="driver", cells=cells), bodies=bodies)
            assert result["committed"], result
            events = [e for e in result["events"] if e["kind"] == "contact.begin"]
            assert len(events) == 1 and set(events[0]["pair"]) == {"rider", "block"}, result["events"]
            rider = next(b for b in result["bodies"] if b["entity_id"] == "rider")
            assert rider["owner_cell"] == cells[1] and abs(rider["position"]["local"][0] - .5) <= .001
            persisted = self.stream(instance, 2)
            assert persisted["committed"] and not any(
                event["kind"] == "contact.begin" for event in persisted["events"]
            ), persisted
            record(self.directory / "samples.jsonl", dict(case="A02", origin=x, views=views, bodies=bodies,
                                                         after=rider, events=events, next_events=persisted["events"]))
        return dict(relative_error_m=max(errors), seam_error_m=max(seams), origins=3, status="passed")

    def recovery(self, physics):
        a, b = self.create(), self.create()
        src = dict(source_id="car", cells=["0,0"])
        dst = dict(source_id="car", cells=["1,0"])
        query = dict(origin=[255.5, 32, 2], direction=[1, 0, 0], max_m=10)
        move = dict(query=query, bodies=self.collision_pair(256) if physics else [])
        baseline = self.stream(a, 1, src)
        first = self.stream(b, 1, src)
        assert baseline["committed"] and first["committed"]
        cells = self.call("world.inspect", summary=True, cells=["1,0", "2,0"])["cells"]
        paths = {c["cell_id"]: self.root / "world-shared" / "cells" / c["cell_revision"] for c in cells}
        delayed, broken = paths["1,0"], paths["2,0"]
        tmp = delayed.with_suffix(".held")
        data = broken.read_bytes()
        prefetch = dict(source_id="ahead", cells=["2,0"], prefetch_only=True)
        delayed.rename(tmp)
        try:
            broken.write_bytes(data + b"!")
            blocked = self.stream(a, 2, dst, **move)
            other = self.stream(b, 2, src, prefetch)
            assert blocked["tick"] == 1 and not blocked["committed"]
            assert blocked["query"]["status"] == "incomplete" and blocked["missing"] == ["1,0"]
            assert other["committed"] and other["tick"] == 2 and "2,0" in other["failures"]
            assert self.call("world.inspect", a, residency=True)["active"] == ["0,0"]
        finally:
            tmp.rename(delayed)
            broken.write_bytes(data)
        retry = self.stream(a, 2, dst, **move)
        assert retry["committed"] and retry["generation"] > blocked["generation"]
        assert retry["query"]["status"] == "complete" and retry["query"]["hit"] is False
        cancelled = self.stream(b, 3, dict(source_id="ahead", action="release"))
        assert "ahead" not in cancelled["sources"]
        resumed = self.stream(b, 4, prefetch, dict(source_id="car", cells=["2,0"], action="teleport"))
        assert resumed["committed"] and resumed["reference_counts"]["2,0"] == 2
        replay = self.call("world.stream", self.create(), replay=baseline["records"] + retry["records"])
        assert replay["active"] == retry["active"] and replay["tick"] == retry["tick"]
        if physics:
            assert replay["events"] == retry["events"] and retry["events"]
            assert replay["bodies"] == retry["bodies"]
        refused = self.stream(b, 5, budget={"ram_bytes": 1})
        assert refused["tick"] == 4 and refused["deficit"]["ram_bytes"] > 0
        assert self.call("world.inspect", b, residency=True)["tick"] == 4
        drained = self.stream(b, 5, dict(source_id="car", action="release"),
                              dict(source_id="ahead", action="release"),
                              references={"2,0": ["gpu:42"]}, budget={"min_resident_ticks": 0})
        assert drained["draining"] == ["2,0"] and drained["active"] == ["2,0"]
        released = self.stream(b, 6, references={})
        assert released["active"] == [] and released["unloaded"] == ["2,0"]
        return dict(status="passed" if physics else "partial", physics=physics,
                    generation=retry["generation"], deficit=refused["deficit"])

    def route(self, rounds):
        self.world = "coastal-full"
        self.build(region=[-32, -32, 31, 31])
        views = [dict(source_id=f"view{i}", position=[-2200 + i * 150, 32, 2],
                      velocity_mps=[30, 0, 0], radius=2, prefetch=4) for i in range(2)]
        stats_by_round = []
        for n in range(rounds):
            instance = self.create()
            result = self.stream(instance, 1, *views, route={"frames": 9000})
            rows = result["samples"]
            assert len(rows) == 9000 and rows[-1]["tick"] == 9000 and all(s["committed"] for s in rows)
            assert all(sample["tick"] == index + 1 for index, sample in enumerate(rows))
            for source in views:
                final = result["sources"][source["source_id"]]["position"]
                end = int(final["cell"][0]) * 256 + final["local"][0]
                assert abs(end - source["position"][0] - 8999 * .5) <= .001
            with (self.directory / "samples.jsonl").open("a", encoding="utf-8") as out:
                for row in rows:
                    out.write(dump(dict(row, case="A05", round=n, instance_id=instance)) + "\n")
            timed = rows[1800:]
            stats_by_round.append(dict(commit_ms=stats([r["commit_ms"] for r in timed]),
                                       step_ms=stats([r["step_ms"] for r in timed]),
                                       peak_estimated_ram=max(r["estimated"]["ram_bytes"] for r in timed)))
            tiny = self.stream(instance, 9001, budget={"ram_bytes": 1})
            assert not tiny["committed"] and tiny["deficit"]["ram_bytes"] > 0
        return dict(status="blocked", reason="No G1 GPU views or hardware memory counters", rounds=stats_by_round)

    def test(self, rounds, no_physics):
        cells = sorted({f"{x // 256 + offset},0" for x in (0, 10**9, -10**9) for offset in (-1, 0)} | {"1,0", "2,0"})
        self.build(cells=cells)
        cases = {"M12-A03": lambda: self.recovery(not no_physics)}
        if not no_physics:
            cases["M12-A02"] = self.crossing
        if rounds:
            cases["M12-A05"] = lambda: self.route(rounds)
        failed = []
        for key, case in cases.items():
            try:
                self.report[key] = case()
            except Exception as exc:
                self.report[key] = dict(status="failed", error=repr(exc))
                failed.append(key)
            finally:
                (self.directory / "report.json").write_text(dump(self.report), encoding="utf-8")
                print(key, self.report[key], flush=True)
        if failed:
            raise SystemExit("Failed: " + ", ".join(failed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/m12/stream/b3d-game.exe"))
    parser.add_argument("--output", type=Path, default=Path(".runtime/m12/trials"))
    parser.add_argument("--rounds", type=int, choices=range(4), default=0)
    parser.add_argument("--no-physics", action="store_true")
    args = parser.parse_args()
    folder = args.output / f"stream-{time.time_ns()}"
    print(folder, flush=True)
    Trial(args.exe, folder).test(args.rounds, args.no_physics)
