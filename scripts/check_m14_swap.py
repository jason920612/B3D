"""Replay the M14-A05 steering swap with locally built, trusted executables."""
import argparse
import hashlib
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BUILTIN = "sample.v1"
EXTERNAL = "clearance.v1"
PLATFORM = "windows-x64" if sys.platform == "win32" else "linux-x64"


def check(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def candidate(library):
    header = sha((ROOT / "game/npc/steer_policy.h").read_bytes())
    source = sha((ROOT / "game/npc/clearance/clearance.cpp").read_bytes())
    pin = sha(f"{EXTERNAL}:{header}:{source}:{PLATFORM}".encode())
    return {"header_sha256": header, "source_sha256": source, "digest": pin,
            "binary_sha256": sha(library.read_bytes())}


def check_registration(registration, lock):
    expected = {"digest": lock["digest"], "binary_sha256": lock["binary_sha256"],
                "implementation": "linked", "license": "project",
                "abi": 1, "module_id": EXTERNAL, "provides": ["b3d.npc.steer.score/1"],
                "platform": PLATFORM, "state_version": 1, "replay": "same-build"}
    for key, value in expected.items():
        check(registration[key] == value, f"Unexpected {key} in {registration}")


def invoke(exe, root, name, params, op="npc.step", reject=False):
    request = {"protocol": "1.0", "request_id": f"{name}-{params['tick']}-{digest(params)[:12]}",
               "operation": "game." + op, "targets": [name], "parameters": params}
    proc = subprocess.run([exe, "--root", root], input=json.dumps(request) + "\n",
                          text=True, encoding="utf-8", capture_output=True, timeout=60)
    check(proc.stdout, f"No response to {request}: {proc.stderr}")
    response = json.loads(proc.stdout)
    if reject:
        check(response["success"] is False and response["error"]["code"] == "CAPABILITY_UNAVAILABLE",
              f"Unexpected rejection result {response}")
        return response["error"]["code"]
    check(proc.returncode == 0 and response["success"], f"Failed {request}: {response}")
    item, = response["result"]["items"]
    check(item["tick"] == params["tick"] and item.pop("target") == name, "Wrong tick or target")
    return item


def record(root, name):
    return root / "npc/instances" / (sha(name.encode()) + ".json")


def reject_candidates(exe, root, name, params, op, pin):
    file = record(root, name)
    before = file.read_bytes()
    errors = {}
    wrong = ("0" if pin[0] != "0" else "1") + pin[1:]
    for key, config in [
        ("unregistered", {"steer_module": "absent.v1"}),
        ("wrong_digest", {"steer_module": EXTERNAL, "steer_module_sha256": wrong}),
    ]:
        errors[key] = invoke(exe, root, name, params | config, op, reject=True)
        check(file.read_bytes() == before, f"{op} altered {name} on {key}")
    return {"tick": params["tick"], "errors": errors, "unchanged_record_sha256": sha(before)}


def reject_stale_states(exe, root, active):
    errors = {}
    for key, value in (("version", 2), ("module_sha256", "f" * 64), ("binary_sha256", "f" * 64)):
        name = "stale-" + key
        state = json.loads(active)
        check(state["npc"]["steering"][key] != value, "Invalid stale lock case")
        state["npc"]["steering"][key] = value
        file = record(root, name)
        with file.open("xb") as output:
            output.write(json.dumps(state).encode())
        before = file.read_bytes()
        errors[key] = invoke(exe, root, name, {"tick": state["tick"] + 1}, reject=True)
        check(file.read_bytes() == before, f"Stale {key} changed")
    return errors


def unlinked(exe, root, active, checkpoint, pin):
    errors = {}
    for name, saved, extra in [
        ("disabled", checkpoint, {"steer_module": EXTERNAL, "steer_module_sha256": pin}),
        ("unavailable", active, {}),
        ("no_implicit_migration", active, {"steer_module": BUILTIN}),
    ]:
        file = record(root, name)
        with file.open("xb") as output:
            output.write(saved)
        tick = json.loads(saved)["tick"] + 1
        errors[name] = invoke(exe, root, name, {"tick": tick} | extra, reject=True)
        check(file.read_bytes() == saved, f"Unlinked build altered {name}")
    fallback = invoke(exe, root, "disabled", {"tick": 5})
    check(fallback["registration"]["module_id"] == BUILTIN, "Built-in unusable after rejection")
    return {"exe_sha256": sha(exe.read_bytes()), "rejected": errors, "continued_tick": fallback["tick"]}


def empty_world(exe, off, root, lock):
    first = invoke(exe, root, "empty", {"tick": 1, "agents": [], "steer_module": EXTERNAL,
                                       "steer_module_sha256": lock["digest"]})
    check_registration(first["registration"], lock)
    file = record(root, "empty")
    saved = file.read_bytes()
    steering = json.loads(saved)["npc"]["steering"]
    check(not first["actors"] and steering["module"] == EXTERNAL
          and steering["module_sha256"] == lock["digest"]
          and steering["binary_sha256"] == lock["binary_sha256"], "Empty instance missing lock")
    code = invoke(off, root, "empty", {"tick": 2}, reject=True)
    check(file.read_bytes() == saved, "Empty instance changed after rejection")
    continued = invoke(exe, root, "empty", {"tick": 2})
    check_registration(continued["registration"], lock)
    return {"record_sha256": sha(saved), "unlinked": code, "continued_tick": continued["tick"]}


def replay(exe, off, root, lock):
    pin = lock["digest"]
    params = {"seed": 781, "agents": [{"entity_id": str(i), "position_m": [0, i * 2, 0]}
                                      for i in range(6)],
              "targets": [{"entity_id": "hero", "position_m": [5, 3, 0]}]}
    names = {"single": 1, "parallel": 4, "control": 1}
    rows = {name: [] for name in names}
    switch = {"steer_module": EXTERNAL, "steer_module_sha256": pin}
    for tick in range(1, 13):
        if tick == 5:
            checkpoint = record(root, "single").read_bytes()
            rejected = reject_candidates(exe, root, "single", {"tick": tick}, "npc.step", pin)
        if tick == 9:
            retained = reject_candidates(exe, root, "parallel", {"tick": tick}, "npc.step", pin)
        for name, workers in names.items():
            extra = params | {"workers": workers} if tick == 1 else {}
            external = tick >= 5 and name != "control"
            if external and tick == 5:
                extra = switch
            result = invoke(exe, root, name, {"tick": tick} | extra)
            state = json.loads(record(root, name).read_bytes())
            npc = state["npc"]
            check(npc.pop("workers") == workers and len(result["actors"]) == 6, f"Bad setup {name}")
            check(result["actors"] == npc["actors"] and state["tick"] == tick, "State not published")
            check(npc["steering"]["module"] == (EXTERNAL if external else BUILTIN), "Unexpected module")
            if external:
                check_registration(result["registration"], lock)
                check(npc["steering"]["module_sha256"] == pin, "Missing persisted digest")
                check(npc["steering"]["binary_sha256"] == lock["binary_sha256"], "Binary mismatch")
            rows[name].append(digest([state, result]))
        check(rows["single"][-1] == rows["parallel"][-1], f"First worker divergence at tick {tick}")
        if tick < 5:
            check(rows["single"][-1] == rows["control"][-1], f"First control divergence at tick {tick}")

    # Rollback uses the original bytes in a new timeline. Never patch a live NPC record.
    active = record(root, "single").read_bytes()
    stale = reject_stale_states(exe, root, active)
    missing = unlinked(off, root, active, checkpoint, pin)
    destination = record(root, "rollback")
    with destination.open("xb") as output:
        output.write(checkpoint)
    rollback = []
    for tick in range(5, 13):
        result = invoke(exe, root, "rollback", {"tick": tick})
        state = json.loads(destination.read_bytes())
        check(state["npc"].pop("workers") == 1, "Rollback worker count changed")
        rollback.append(digest([state, result]))
        check(rollback[-1] == rows["control"][tick - 1], f"First rollback divergence at tick {tick}")
    check(active == record(root, "single").read_bytes(), "Rollback changed original branch")
    check(destination.read_bytes() == record(root, "control").read_bytes(), "Control file mismatch")
    return {"actors": 6, "ticks": 12, "workers": [1, 4], "switch_tick": 5,
            "worker_first_divergence": None, "worker_state_digests": rows["single"],
            "checkpoint_sha256": sha(checkpoint), "rejected_on_builtin": rejected,
            "rejected_stale_state": stale, "unlinked_build": missing,
            "rejected_on_candidate": retained, "candidate_final_sha256": sha(active),
            "rollback_ticks": len(rollback), "rollback_first_divergence": None,
            "rollback_state_digests": rollback, "rollback_final_sha256": sha(destination.read_bytes())}


def compare_scores(exe, root, lock):
    agents = [{"entity_id": "walker", "position_m": [0, 0, 0], "velocity_mps": [4, 0, 0],
               "desired_mps": [4, 0, 0], "acceleration_mps2": 240, "turn_radps": 190},
              {"entity_id": "van", "kind": "vehicle", "position_m": [1.5, .7, 0]}]
    operation = "crowd.steer"
    request = {"agents": agents, "tick": 1}
    initial = invoke(exe, root, "score", request, operation)
    cautious = invoke(exe, root, "other", request | {"steer_module": "cautious.v1"}, operation)
    second = {"tick": 2, "agents": agents}
    errors = reject_candidates(exe, root, "score", second, operation, lock["digest"])
    external = invoke(exe, root, "score", second | {
        "steer_module": EXTERNAL, "steer_module_sha256": lock["digest"]}, operation)
    check_registration(external["registration"], lock)
    repeat = invoke(exe, root, "score", {"tick": 3, "agents": agents[::-1]}, operation)
    check(external | {"tick": 3} == repeat, "Implicit locked score changed on restart")
    reverted = invoke(exe, root, "score", {"tick": 4, "agents": agents, "steer_module": BUILTIN}, operation)
    check(initial | {"tick": 4} == reverted, "Failed to switch back to the built-in score")
    velocities = {}
    for row, policy in ((initial, BUILTIN), (cautious, "cautious.v1"), (external, EXTERNAL)):
        check(row["steer_module"] == policy, "Wrong policy")
        by_id = {item["entity_id"]: item["velocity_mps"] for item in row["items"]}
        check(by_id["van"] == [0, 0, 0], "Unexpected external motion")
        velocities[policy] = by_id["walker"]
    check(velocities[BUILTIN] == velocities["cautious.v1"] == [4, 0, 0], "Expected straight path")
    vx, vy, vz = velocities[EXTERNAL]
    check(vx > 0 and vy < 0 and vz == 0 and math.hypot(vx, vy) <= 4.000001, "No safe detour")
    return {"agents": agents, "velocity_mps": velocities, "rejections": errors,
            "registration": external["registration"], "restarted": True, "restored_builtin": True}


def verify_crossing(row, trace):
    expected_ids = {f"{side}{i}" for side in "AB" for i in range(100, 120)}
    grants = row["grants"]
    check(len(grants) == row["finished"] == 40 and {g["id"] for g in grants} == expected_ids,
          "Incomplete or duplicate crossing")
    check(row["max_batch"] <= 2 and row["expired_inside"], "Unsafe lease arbitration")
    movement = [json.loads(line) for line in trace.read_bytes().splitlines()]
    check(len(movement) == row["sweeps"] == row["tick"] - 1, "Missing sweep records")
    closed, expired = 0, 0
    tick = 1
    for grant in grants:
        actor = grant["id"]
        sign = 1 if actor.startswith("A") else -1
        previous = [-1.6 * sign, (int(actor[1:]) - 99) * .8 * sign, .8]
        check(grant["start_tick"] == tick < grant["exit_tick"] <= row["tick"], "Grant gap")
        while tick < grant["exit_tick"]:
            step = movement[tick - 1]
            check(step["id"] == actor and step["tick"] == tick, f"Wrong owner at tick {tick}")
            check(step["support_id"] == "deck", f"Unsupported at tick {tick}")
            check(step["closed"] == (26 <= tick < 426), f"Closure mismatch at tick {tick}")
            position, velocity = step["position_m"], step["v"]
            if step["closed"]:
                check(actor == "A100" and math.hypot(*velocity) < 1e-9, "Unsafe movement")
                closed += 1
                expired += int(step["expired"])
            check(abs(position[0]) > 1.25 or abs(position[1]) < .25, "Outside corridor")
            for axis in range(3):
                delta = position[axis] - previous[axis]
                check(abs(delta - step["applied_delta"][axis]) < 1e-9, "Displacement mismatch")
                check(abs(delta - velocity[axis] / 60 + step["blocked_delta"][axis]) < 1e-8,
                      "Incorrect sweep accounting")
            previous = position
            tick += 1
        check(previous[0] * sign > 1.25, f"Early release for {actor}")
    check(closed == row["closed_ticks"] == 400 and expired > 0 and tick == row["tick"],
          "Closure or completion count mismatch")
    return {"module": row["module"], "trace_sha256": sha(trace.read_bytes()),
            "grants_sha256": digest(grants), "closed_with_expired_lease": expired,
            **{key: row[key] for key in ("finished", "tick", "sweeps", "closed_ticks", "max_batch",
                                         "state_sha256")}}


def bridge(exe, root, lock):
    prefix = root / "bridge"
    proc = subprocess.run([exe, prefix], capture_output=True, timeout=300)
    check(proc.returncode == 0, f"Bridge checks failed: {proc.stderr}")
    rows = json.loads(proc.stdout)
    check(len(rows) == 3 and {r["module"] for r in rows} == {BUILTIN, "cautious.v1", EXTERNAL},
          "Incomplete bridge test matrix")
    check_registration(next(r["registration"] for r in rows if r["module"] == EXTERNAL), lock)
    return [verify_crossing(row, root / f"bridge.{row['module']}.jsonl") for row in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True, help="Trusted native build directory")
    parser.add_argument("--without-policy", type=Path, required=True,
                        help="Trusted build directory with B3D_NPC_CLEARANCE=OFF")
    parser.add_argument("--output", type=Path, required=True, help="New JSON report")
    args = parser.parse_args()
    check(not args.output.exists(), f"Report already exists: {args.output}")
    build = args.build.resolve()
    exe = build / ("b3d-game.exe" if sys.platform == "win32" else "b3d-game")
    off = args.without_policy.resolve() / exe.name
    original_off_hash = sha(off.read_bytes())
    test = build / ("m14_steer_test.exe" if sys.platform == "win32" else "m14_steer_test")
    lib = build / ("b3d_npc_clearance.lib" if sys.platform == "win32" else "libb3d_npc_clearance.a")
    inputs = [exe, test, lib, ROOT / "tests/test_m14_steer.cpp", Path(__file__)]
    hashes = {p.name: sha(p.read_bytes()) for p in inputs}
    lock = candidate(lib)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        report = {"schema": "b3d.m14.steer.swap.1", "platform": PLATFORM, "sha256": hashes,
                  "candidate": lock, "scores": compare_scores(exe, root, lock),
                  "empty_world": empty_world(exe, off, root, lock),
                  "replay": replay(exe, off, root, lock), "bridge": bridge(test, root, lock)}
    check(hashes == {p.name: sha(p.read_bytes()) for p in inputs} and lock == candidate(lib)
          and sha(off.read_bytes()) == original_off_hash,
          "Build changed during acceptance")
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(sha(args.output.read_bytes()), args.output)


if __name__ == "__main__":
    main()
