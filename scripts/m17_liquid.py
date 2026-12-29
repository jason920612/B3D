"""M17-A05/A06. Use the shared native runner so replay and failure use the CLI path."""
import math


def check(run):
    tank = {"system_id": "dock", "type": "liquid", "area_m2": 1.0}

    def flow(**payload):
        return {"system_id": "dock", "tick": 1, "kind": "flow", "payload": payload}

    def frames(config, triggers=(), steps=1):
        return [row["systems"]["dock"] for row in run([tank | config], list(triggers), steps=steps)]

    def reject(config, triggers, code, detail=None):
        try:
            frames(config, triggers)
        except RuntimeError as exc:
            msg = str(exc)
            assert code in msg and (detail is None or detail in msg), msg
            if code == "EXECUTION_FAILED" and hasattr(run, "call"):
                # A failed step must leave the last accepted trigger revision intact.
                expected = run.rev
                assert run.call("inspect", {})["revision"] == expected
            return msg
        raise AssertionError(f"{code} expected for {config} and {triggers}")

    static = {"sealed": True, "level_m": 1.0, "height_m": 1.25}
    a05 = {}
    for case, velocity in (("stationary", [0, 0, 0]), ("translated", [2, -3, 0.5])):
        rows = frames(static | {"velocity_m_s": velocity}, steps=600)
        assert len(rows) == 600
        drift = max(abs(s["mass_kg"] / 1000.0 - 1.0) for s in rows)
        error = max(abs(s["cells"][0]["world_z_m"] - velocity[2] * tick / 60 - 1)
                    for tick, s in enumerate(rows, 1))
        assert drift <= .001 and error <= .01
        for tick, s in enumerate(rows, 1):
            cell = s["cells"][0]
            assert s["wall_crossings"] == 0 and 0 <= cell["volume_m3"] <= cell["capacity_m3"]
            assert s["momentum_kg_m_s"] == [v * 1000 for v in velocity]
            assert math.dist(s["origin_m"], [v * tick / 60 for v in velocity]) < 1e-8
            assert len(cell["samples"]) == 4
            assert all(sample["rho_kg_m3"] == 1000 for sample in cell["samples"])
        a05[case] = {"mass_relative_drift": drift, "level_error_m": error, "last": rows[-1]}

    full = static | {"height_m": 1.0}
    piston = {"area_m2": 1.0, "stroke_m": .001}
    a05["piston_conflict"] = reject(full, [flow(pistons=[piston, piston])],
                                    "EXECUTION_FAILED", "0.002")
    pair = full | {"second_level_m": 1.0}
    a05["local_conflict"] = reject(pair, [flow(cell=0, pistons=[piston]),
                                          flow(cell=1, pistons=[piston | {"stroke_m": -.001}])],
                                   "EXECUTION_FAILED", "0.001")
    added = frames({}, [flow(rate_m3_s=.1, duration_ticks=60)], steps=60)[-1]
    assert abs(added["level_m"] - .3) <= .01 and abs(added["source_debit_m3"] - .1) < 1e-9
    assert abs(added["source_m3"] - .9) < 1e-9
    a05["inlet"] = added
    limited = frames({"source_m3": .05, "level_m": .99}, [flow(rate_m3_s=6)])[0]
    assert limited["source_m3"] == 0 and abs(limited["overflow_m3"] - .04) < 1e-10
    drained = frames({}, [flow(rate_m3_s=-30)])[0]
    assert drained["mass_kg"] == 0 and drained["drained_m3"] == .2
    a05["overflow_m3"] = limited["overflow_m3"]
    a05["drained_m3"] = drained["drained_m3"]

    a06 = {"two_way": reject({"coupling": "two_way"}, [], "CAPABILITY_UNAVAILABLE")}
    partition = {"system_id": "dock", "kind": "release", "tick": 2, "payload": {"anchor": "partition"}}
    rows = frames({"second_level_m": .8}, [partition], steps=240)
    assert rows[0]["components"] == [[0], [1]] and rows[-1]["components"] == [[0, 1]]
    assert all(abs(c["level_m"] - .5) <= .01 for c in rows[-1]["cells"])
    for s in rows[1:]:
        assert abs(s["mass_kg"] - 1000) < 1e-7 and s["pressure_residual_pa"] < 1e-7
        assert s["transfer_energy_change_j"] <= 1e-8 and s["max_relative_residual"] < 1e-8
    last = rows[-1]
    a06["settle_s"] = (last["settled_tick"] - last["opened_tick"] + 1) / 60
    a06["max_pressure_residual_pa"] = max(s["pressure_residual_pa"] for s in rows)
    a06["last"] = last
    if hasattr(run, "call"):
        gate = {"system_id": "gate", "type": "fracture"}
        linked = tank | {"second_level_m": .8, "partition_system_id": "gate"}
        impact = {"system_id": "gate", "kind": "load", "tick": 2,
                  "payload": {"work_j": 10, "point": [0, 0, 0]}}
        coupled = run([gate, linked], [impact], steps=3, replay=1)
        assert coupled[0]["systems"]["dock"]["components"] == [[0], [1]]
        assert coupled[1]["systems"]["dock"]["components"] == [[0, 1]]
        assert [e["kind"] for e in coupled[1]["events"]] == ["fracture.break", "water.connected"]
        a06["partition_events"] = coupled[1]["events"]
    buoy = run([tank | {"buoy": True}], [flow(rate_m3_s=.3, duration_ticks=60)], steps=120)
    rises = [e for row in buoy for e in row["events"] if e["kind"] == "buoy.rise"]
    assert len(rises) == 1
    assert abs(buoy[-1]["systems"]["dock"]["buoy_z_m"] - .4) < .001
    a06["signal"] = rises[0]
    return {"M17-A05": a05, "M17-A06": a06}
