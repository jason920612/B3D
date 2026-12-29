"""M17 預切分割、損傷功與幾何交接的原生驗收。"""
import math


def check(run):
    fence = {"system_id": "gate", "entity_id": "fence", "type": "fracture"}

    def trigger(tick, kind, **payload):
        return {"system_id": "gate", "entity_id": "fence", "tick": tick, "kind": kind,
                "source": "fixture", "sequence": tick, "payload": payload}

    def reject(config, inputs, code):
        try:
            run([fence | config], inputs, steps=1)
        except RuntimeError as exc:
            assert code in str(exc), str(exc)
            return str(exc)
        raise AssertionError(f"Expected {code}")

    balls = [{"fragment_id": name, "position": [x, 0, 0], "mass_kg": 1, "radius_m": .5}
             for name, x in [("left", -1), ("right", 1)]]
    free = fence | {"fragments": balls, "omega": [0, 0, 2],
                    "bonds": [{"id": "joint", "a": "left", "b": "right", "threshold_j": 0}]}
    release = trigger(1, "release", anchor="joint")
    split = run([free], [release])[0]["systems"]["gate"]
    for result in split["split"].values():
        assert abs(result["kinetic_j"] - 4.4) <= .000441
        assert abs(result["angular_momentum"][2] - 4.4) <= .000441
        assert math.hypot(*result["linear_momentum"]) <= .000001
        assert abs(result["inertia"][2][2] - 2.2) < 1e-8
        assert result["mass_kg"] == 2 and result["center"] == [0, 0, 0]
    assert sorted(b["velocity"][1] for b in split["bodies"].values()) == [-2, 2]
    assert all(b["omega"] == [0, 0, 2] for b in split["bodies"].values())
    assert split["fracture_work_j"] == 0

    wall = fence | {"supports": {"pin": {"fragment_id": "left"}},
                    "contacts": [{"fragment_id": "left", "other": "wall", "age_ticks": 18}]}
    unpin = trigger(1, "release", anchor="pin")
    unlocked = run([wall], [unpin])[0]["systems"]["gate"]
    assert unlocked["balance"]["kinetic_j"] == 0 and not unlocked["supports"]
    assert unlocked["work_ledger"][0]["support_impulse"] == [0, 0, 0]
    assert unlocked["contacts"][0]["age_ticks"] == 18

    first = trigger(1, "load", point=[0, 0, 0], work_j=9)
    last = trigger(2, "load", point=[0, 0, 0], work_j=1)
    rows = run([wall], [first, last, last], steps=2, replay=1)
    old, new = (row["systems"]["gate"] for row in rows)
    assert old["fracture_work_j"] == 9 and old["geometry_version"] == 1
    assert old["sweeps"][0]["blocked"] and old["sweeps"][0]["shell_id"] == "joint"
    assert new["fracture_work_j"] == 10 and new["geometry_version"] == 2
    assert [item["spent_j"] for item in new["work_ledger"]] == [9, 1]
    assert new["balance"]["kinetic_j"] == 0 and len(new["bodies"]) == 2
    assert new["contacts"][0]["body_id"] == new["supports"]["pin"]["body_id"] != "fence"
    assert new["contacts"][0]["age_ticks"] == 18
    gap, plank = new["sweeps"]
    assert not gap["blocked"] and plank["blocked"] and plank["shell_id"] == "left"
    assert abs(plank["fraction"] - .44375) < 1e-8
    events = [e for row in rows for e in row["events"] if e["kind"] == "fracture.break"]
    assert len(events) == 1 and events[0]["tick"] == 2 and events[0]["fracture_work_j"] == 10
    assert events[0]["child_ids"] == sorted(new["bodies"]) and events[0]["parent_id"] == "fence"
    assert new["tombstones"] == [{"body_id": "fence", "tick": 2, "geometry_version": 1}]

    three = fence | {"fragments": balls + [balls[0] | {"position": [0, 0, 0], "fragment_id": "mid"}],
                     "bonds": [{"id": name, "a": name, "b": "mid", "threshold_j": 8,
                                "weight": weight} for name, weight in (("left", 1), ("right", 2))]}
    for bond in three["bonds"]:
        bond["id"] += "_link"
    distributed = run([three], [first])[0]["systems"]["gate"]
    assert distributed["work_ledger"][0]["allocated_j"] == {"left_link": 3., "right_link": 6.}
    overlap = [balls[0], balls[1] | {"position": [-.75, 0, 0]}]
    errors = {"overlap": reject({"fragments": overlap}, [], "INVALID_ARGUMENT"),
              "missing_neighbor": reject({"neighbors_ready": False},
                                         [trigger(1, "load", point=[0, 0, 0], work_j=10)],
                                         "CAPABILITY_UNAVAILABLE")}
    return {"M17-A01": {"rotor": split, "fixture": unlocked},
            "M17-A02": {"before": old, "after": new, "event": events[0],
                        "distribution": distributed["work_ledger"], "rejected": errors}}
