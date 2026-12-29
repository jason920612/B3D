"""M9、M10、M11 同一工作根的跨模組原生驗收。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import subprocess
import uuid

import check_m11_optics_gpu as optics
import m10_seat as seat
import m9_rotation as rotation
from tests.test_m9_energy import touching, ZERO
from tests.test_m9_solver import sphere


class Probe:
    def __init__(self, exe, root):
        self.exe = exe
        self.root = root
        self.log = root / "probe"
        self.log.mkdir()

    def invoke(self, operation, target=None, **params):
        req = dict(protocol="1.0", request_id=uuid.uuid4().hex, operation=operation, parameters=params)
        if target:
            req["targets"] = [target]
        p = subprocess.run([self.exe, "--root", self.root], input=json.dumps(req) + "\n",
                           encoding="utf8", capture_output=True, timeout=90)
        if not p.stdout:
            raise RuntimeError((p.returncode, p.stderr))
        reply = json.loads(p.stdout)
        seat.save(self.log / (req["request_id"] + ".json"), [req, reply])
        return reply

    def physics(self, name, verb, **params):
        reply = self.invoke("game.physics." + verb, name, **params)
        assert reply["success"], reply
        return reply["result"]["items"][0]

    def energy(self):
        self.physics("island", "configure", bodies=touching(), backend="sweep", gravity_mps2=ZERO)
        result = self.physics("island", "intent", ticks=1, intents=[])
        velocities = [b["velocity_mps"][0] for b in sorted(result["bodies"], key=lambda b: b["position_m"][0])]
        assert math.dist(velocities, [1, 2, 3]) < 1e-8
        joules = result["energy"]["after"]["total_j"]
        assert abs(joules - 7) < 1e-8
        digest = self.physics("island", "inspect")["digest"]
        # 另一接觸群的非彈性損失不能掩蓋第一組異常增能。
        bodies = touching(overlap=.001) + [sphere("d", 10, 10, 0), sphere("e", 11, 0, 0)]
        self.physics("inland", "configure", bodies=bodies, backend="reference", gravity_mps2=ZERO)
        before = self.physics("inland", "inspect")
        rejected = self.invoke("game.physics.intent", "inland", ticks=2, intents=[])
        assert not rejected["success"] and rejected["error"]["code"] == "EXECUTION_FAILED"
        details = rejected["error"]["details"]
        assert details["diagnostic"] == "ENERGY_GAIN" and details["phase"] == "impulse"
        assert abs(details["gain_j"] - 1/3) < 1e-8
        after = self.physics("inland", "inspect")
        assert all(before.get(k) == after.get(k) for k in ("tick", "digest", "revision", "events"))
        assert self.physics("island", "inspect")["digest"] == digest
        return dict(velocities=velocities, joules=joules, digest=digest,
                    rejected=details["diagnostic"], gain_j=details["gain_j"])

    def optical(self):
        reply = self.invoke("game.lighting.validate", fixtures=["photometry", "furnace"],
                            optics_backend="d3d12", debug=True)
        assert reply["success"], reply
        m = reply["result"]["measurements"]
        optics.validate(m)
        return dict(photometry=m["A01"]["gpu"], furnace=m["A02"]["gpu"],
                    adapter=m["optics_gpu"]["name"], errors=m["optics_gpu"]["validation_errors"])

    def oblique(self):
        angle = .37
        axis = rotation.yaw([1, 2, 2], angle)
        delta = [v * .8 for v in axis]
        # 轉過四分之一圈時剛好接觸。
        x, y = 1.5, .06
        quarter = [(x-4*y)/9, (8*x+4*y)/9, (-4*x+7*y)/9]
        position = [v+d*.25 for v, d in zip(rotation.yaw(quarter, angle), delta)]
        self.physics("moving", "configure", bodies=[rotation.body(position)], backend="sweep")
        before = self.physics("moving", "inspect")
        query = rotation.sweep("oblique", axis, delta_m=delta, yaw_rad=angle)
        result, = self.physics("moving", "query", queries=[query])["results"]
        hit, = result["hits"]
        error = abs(hit["fraction"] * abs(query["angle_rad"]) - math.pi/2)
        assert error < 1e-6 and hit["entity_id"] == "target" and result["status"] == "complete"
        assert before["digest"] == self.physics("moving", "inspect")["digest"]
        return dict(angle_error_rad=error, digest=before["digest"])


def combined(args, checkpoint, folder):
    with seat.realm(args, folder, ["island"], checkpoint) as (server, client):
        peers = {p: seat.join(client, "island", p) for p in reversed(seat.PLAYERS)}
        tick = seat.inspect_state(folder)["tick"] + 1
        for p, (peer, seq) in peers.items():
            assert seat.submit(client, "island", peer, seq+1, tick, seat.INTERACT)["status"] == "queued"
        server.call("step", ticks=1)
        state = seat.inspect_state(folder)
        assert state["shared"]["driver"] == "alice" and not state["players"]["bob"]["driving"]
        probe = Probe(args.build / "b3d-game.exe", folder)
        current = folder / "network/checkpoint.json"
        digest = seat.digest(current)
        with ThreadPoolExecutor(max_workers=3) as pool:
            checks = {"energy": probe.energy, "rotation": probe.oblique, "lighting": probe.optical}
            futures = {k: pool.submit(fn) for k, fn in checks.items()}
            report = {k: f.result() for k, f in futures.items()}
        assert seat.digest(current) == digest
        for p, (peer, seq) in peers.items():
            action = dict(action="drive", value=1.0) if p == "alice" else dict(action="ui", value="retry")
            assert seat.submit(client, "island", peer, seq+2, tick+1, [action])["status"] == "queued"
        server.call("step", ticks=1)
        assert probe.physics("island", "inspect")["digest"] == report["energy"]["digest"]
        assert probe.physics("moving", "inspect")["digest"] == report["rotation"]["digest"]
        report["checkpoint_while_driving"] = digest
        return report


def run(args):
    args.build = args.build.resolve(strict=True)
    args.server, args.client = [args.build / f"b3d-{n}.exe" for n in ("server", "client")]
    args.trace = args.output.resolve() / "solo.jsonl"
    args.output.mkdir(parents=True)
    player = args.build / "b3d-island.exe"
    result = subprocess.run([player, "--headless", "--seed", "42", "--trace", args.trace],
                            cwd=args.output, capture_output=True, check=True, timeout=180)
    solo = json.loads(result.stdout)
    assert solo["observation"]["returned"] and solo["observation"]["rewards"] == 1
    checkpoint = seat.prepare(args, args.output / "base")
    original = seat.digest(checkpoint)
    control = seat.race(args, checkpoint, args.output / "control", seat.PLAYERS, False)
    report = combined(args, checkpoint, args.output / "retry")
    assert original == seat.digest(checkpoint)
    a, b = [seat.inspect_state(args.output / name) for name in ["control", "retry"]]
    assert b["players"]["bob"]["position_m"] == b["players"]["bob"]["checkpoint"]
    assert b["players"]["alice"]["driving"] and not b["players"]["bob"]["driving"]
    assert b["shared"]["driver"] == "alice" and b["shared"]["car_velocity"][0] > 0
    fields = ("driver", "car_velocity", "car_angular", "car_control", "car_position_m", "car_yaw")
    assert all(a["shared"][k] == b["shared"][k] for k in fields)
    binaries = [player, args.server, args.client, args.build / "b3d-game.exe"]
    report.update(control=control["after"]["vehicle"], retry=seat.record(b)["vehicle"], tick=b["tick"],
                  checkpoint=original, solo_tick=solo["tick"], solo_digest=solo["digest"],
                  binaries={f.name: seat.digest(f) for f in binaries},
                  logs={p.relative_to(args.output).as_posix(): seat.digest(p)
                        for p in sorted(args.output.glob("*/commands.json"))})
    seat.save(args.output / "report.json", report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    if not __debug__:
        parser.error("Run without -O")
    run(parser.parse_args())
