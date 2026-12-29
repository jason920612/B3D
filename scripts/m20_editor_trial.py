"""Exercise the packaged editor and native game host, without importing working tree modules."""
import hashlib
import json
from pathlib import Path
import sys


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(editor, evidence):
    sys.path.insert(0, str(editor))
    from b3d import m19player
    if not Path(m19player.__file__).resolve().is_relative_to(editor):
        raise RuntimeError("trial code did not load from the editor package")
    host = editor / ".runtime/game/build/b3d-game.exe"
    evidence.mkdir(parents=True)
    rows = []
    for world in ("harbor", "orchard"):
        for seed in (7, 11, 19):
            case = dict(suite_id="lighthouse_layout_v1", policy_id="driver_rules_v1", world_id=world,
                        seed=seed, executable=str(host), budget={"max_wall_seconds": 150})
            result = m19player.play(None, None, case)
            if result["verdict"] != "pass" or result["last"]["returned"] is not True:
                raise RuntimeError((world, seed, result["reason"]))
            blob = json.dumps(result, sort_keys=True, separators=(",", ":")).encode()
            (evidence / f"{world}-{seed}.json").write_bytes(blob)
            coords = result["state_fields"].index("position_m")
            route = [r[coords] for r in result["states"]]
            rows.append(dict(world=world, seed=seed, weather=result["initial"]["weather"],
                             door=result["initial"]["door_bindings"]["warehouse_door"]["center_m"],
                             ticks=result["ticks"], events=result["events"], report_sha256=digest(blob),
                             positions_sha256=digest(json.dumps(route).encode())))
    if len({r["positions_sha256"] for r in rows}) != 6 or len({r["weather"] for r in rows}) != 2:
        raise RuntimeError("layout ignored by the packaged host")
    summary = dict(passed=True, host_sha256=digest(host.read_bytes()), cases=rows)
    (evidence / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    print(json.dumps(summary))


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
