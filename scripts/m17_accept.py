"""在新目錄對原生 M17 執行 A01–A08，保存逐步軌跡及版本。"""
import argparse
import gzip
import hashlib
import importlib
import json
import math
from pathlib import Path
import platform
import subprocess
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[1]


class Runner:
    def __init__(self, exe, output, backend):
        self.exe = exe.resolve()
        self.output = output
        self.backend = backend
        self.output.mkdir(parents=True, exist_ok=False)
        self.world = self.create("dock")
        self.rev = None
        self.number = 0

    def request(self, op, targets, params, req=None, **options):
        data = dict(protocol="1.0", request_id=req or uuid.uuid4().hex, targets=targets,
                    operation=op, parameters=params, **options)
        r = subprocess.run([str(self.exe), "--root", str(self.output / "runtime")],
                           input=json.dumps(data).encode(), capture_output=True, check=False)
        if not r.stdout:
            raise RuntimeError(f"Native process failed {r.returncode} {r.stderr!r}")
        response = json.loads(r.stdout)
        with (self.output / "requests.jsonl").open("a", encoding="utf8") as f:
            f.write(json.dumps(dict(request=data, error=response.get("error"))) + "\n")
        if not response["success"]:
            raise RuntimeError(json.dumps(response["error"]))
        return response["result"]["items"]

    def create(self, world):
        return self.request("game.runtime.create", [world], {"fixture": "counter"})[0]["instance_id"]

    def call(self, op, params, **options):
        if self.rev is not None and op != "inspect":
            options["base_revision"] = self.rev
        data = self.request("game.effects." + op, [self.world], params, **options)[0]
        self.rev = data["revision"]
        return data

    def __call__(self, systems, triggers=(), steps=1, replay=None, **options):
        self.number += 1
        self.call("configure", dict(systems=systems, tick=0, backend=self.backend, **options))
        entities = {s["system_id"]: s.get("entity_id", s["system_id"]) for s in systems}
        for i, trigger in enumerate(triggers):
            self.call("trigger", {"source": "test", "sequence": i + 1,
                                  "entity_id": entities[trigger["system_id"]], **trigger})
        result = self.call("step", {"steps": steps, "trace": True})
        self.peak = result.get("host_peak_working_set_bytes")
        frames = result["frames"]
        assert len(frames) == steps
        if replay is not None:
            self.call("restore", {"tick": replay})
            repeat = self.call("step", {"steps": steps - replay, "trace": True})["frames"]
            for old, new in zip(frames[replay:], repeat, strict=True):
                assert old["digest"] == new["digest"] and old["events"] == new["events"], new["tick"]
        with gzip.open(self.output / f"frames_{self.number:03}.json.gz", "wt", encoding="utf8") as f:
            json.dump(frames, f, separators=(",", ":"))
        return frames


def check_route(run):
    systems = [{"type": typ, "system_id": key} for typ, key in
               [("fracture", "gate"), ("cloth", "sail"), ("soft", "fender"), ("liquid", "tank"),
                ("particles", "dust")]]
    systems[3]["buoy"] = True
    triggers = [
        dict(system_id="gate", kind="load", tick=1, payload=dict(work_j=10, point=[0, 0, 0])),
        dict(system_id="sail", kind="load", tick=3, payload=dict(point=[0, 0, 0], force=[0, 2, 0], duration=5)),
        dict(system_id="fender", kind="load", tick=5, payload=dict(height=.8, duration=15)),
        dict(system_id="fender", kind="release", tick=20, payload={}),
        dict(system_id="tank", kind="flow", tick=21, payload=dict(rate_m3_s=.3, duration_ticks=60))]
    rows = run(systems, triggers, steps=120, replay=1)
    first, first_rev = run.world, run.rev
    run.world, run.rev = run.create("other"), None
    systems[-1]["views"] = [[0, -2, 1.6], [0, 2, 1.6]]
    alternate = run(systems, triggers, steps=120, budget={"particles": 0})
    assert alternate[-1]["systems"]["dust"]["culled_total"] > 0
    for a, b in zip(rows, alternate, strict=True):
        assert a["digest"] == b["digest"] and a["order"] == b["order"], a["tick"]
    events = [e for frame in rows for e in frame["events"]]
    assert [e["kind"] for e in events] == ["fracture.break", "buoy.rise"]
    assert rows[0]["systems"]["gate"]["sweeps"][1]["blocked"]
    before = run.rev
    try:
        run.call("step", {"steps": 1, "authoritative": 0})
        raise AssertionError("Missing quota failure")
    except RuntimeError as exc:
        assert "RESOURCE_EXHAUSTED" in str(exc)
    assert run.call("inspect", {})["revision"] == before
    try:
        run.request("game.effects.restore", [run.world], {"tick": 1}, base_revision=first_rev)
        raise AssertionError("Stale revision changed a workspace")
    except RuntimeError as exc:
        assert "REVISION_CONFLICT" in str(exc)
    assert run.call("inspect", {"tick": 1, "system_id": "gate", "fields": ["sweeps"]})[
        "state"]["systems"] == {"gate": {"sweeps": rows[0]["systems"]["gate"]["sweeps"]}}
    cancel = "game_" + uuid.uuid4().hex
    (run.output / "runtime" / (cancel + ".cancel")).write_bytes(b"1")
    try:
        run.call("step", {"steps": 1}, req=cancel)
        raise AssertionError("Cancelled step was applied")
    except RuntimeError as exc:
        assert "CANCELLED" in str(exc)
    assert run.call("inspect", {})["revision"] == before
    healthy = run.request("game.effects.step", [first], {"steps": 1}, base_revision=first_rev)
    assert healthy[0]["tick"] == 121
    run.call("configure", {"systems": [{"system_id": "tank", "type": "liquid"}], "tick": 0})
    try:
        run.request("game.effects.step", [first, run.world], {"steps": 1, "authoritative": 1})
        raise AssertionError("Missing partial failure")
    except RuntimeError as exc:
        issue = json.loads(str(exc))
        assert issue["code"] == "PARTIAL"
        rejected, committed = issue["details"]["items"]
        assert rejected["error"]["code"] == "RESOURCE_EXHAUSTED"
        assert committed["tick"] == 1
    assert run.call("inspect", {})["state"]["tick"] == 1
    positions = [[-9, 29, 0], [-9, 31, 0], [-8, 32, 0], [-6, 32, 0], [-4, 32, 0]]
    positions.extend([[-4, 32, 0]] * 18 + [[-2, 32, 0]] * 90)
    run.call("configure", {"profile": "dock", "tick": 0, "backend": run.backend})
    route = run.call("step", {"steps": len(positions), "positions_m": positions, "trace": True})["frames"]
    assert route[-1]["stage"] == 5 and len(route[0]["solids"]) == 2
    assert route[0]["events"][0]["position"] == [-8, 29, 1]
    assert min(row["systems"]["fender"]["height"] for row in route) < .81
    run.call("restore", {"tick": 1})
    replay = run.call("step", {"steps": len(positions)-1, "trace": True})["frames"]
    assert all(a["digest"] == b["digest"] for a, b in zip(route[1:], replay, strict=True))
    with gzip.open(run.output / "dock.json.gz", "wt", encoding="utf8") as f:
        json.dump(route, f, separators=(",", ":"))
    from m17_view import save_view
    save_view(run.output / "dock.html", route)
    costs = {}
    for key in rows[0]["order"]:
        times = sorted(frame["duration_us"][key] for frame in rows)
        costs[key] = [times[math.ceil(len(times)*p)-1] for p in (.5, .95, .99)]
    return {"M17-A07": {"events": events, "timings_us_p50_p95_p99": costs,
                         "cancelled_revision": before, "steps_equal": len(rows),
                         "host_peak_working_set_bytes": run.peak,
                         "max_snapshot_bytes": max(len(json.dumps(row).encode()) for row in rows),
                         "culled": alternate[-1]["systems"]["dust"]["culled_total"]}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=ROOT / ".runtime/m17/check/b3d-game.exe")
    parser.add_argument("--out", type=Path, default=ROOT / ".runtime/m17" / uuid.uuid4().hex)
    parser.add_argument("--only", nargs="+", default=["fracture", "deform", "liquid", "route", "visual"])
    parser.add_argument("--backend", nargs="+", default=["cpu", "audit"])
    args = parser.parse_args()
    assert __debug__, "Run without -O"
    print(args.out, flush=True)
    report = {"version": hashlib.sha256(args.exe.read_bytes()).hexdigest(), "platform": platform.platform(),
              "failures": []}
    for backend in args.backend:
        run = Runner(args.exe, args.out.resolve() / backend, backend)
        report[backend] = {}
        for domain in args.only:
            try:
                func = check_route if domain == "route" else importlib.import_module("m17_" + domain).check
                data = func(run)
                report[backend].update(data)
                print(backend, domain, "passed", flush=True)
            except Exception:
                report["failures"].append([backend, domain, traceback.format_exc()])
                traceback.print_exc()
            (args.out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    if report["failures"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
