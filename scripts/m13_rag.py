"""M13-A03 透過實例操作重現交接、偏心衝擊和起身淨空檢查。"""
import math


def check(call, graph_digest):
    target = "rag13"
    ids = ["rest", "platform", "strike", "sampled", "joint"]
    zero = [0, 0, 0]

    def op(name, who, tick=0, **parameters):
        result = call("animation." + name, dict(
            entity_ids=[who], tick=tick, **parameters), target=target)
        if name != "play":
            return result["actors"][who]

    for who in ids:
        rig = [{"bone_id": "root", "offset_m": [0, 0, .9], "mass_kg": 2,
                "radius_m": .1, "inertia_kg_m2": .25}]
        if who == "joint":
            rig += [{"bone_id": "head", "parent_id": "root", "offset_m": [0, 0, 1.5],
                     "mass_kg": 1, "radius_m": .1}]
        op("play", who, action="start", graph_digest=graph_digest, inputs={},
           position_m=[0, 1.5, 0], previous_position_m=[-1 / 60 if who == "platform" else 0, 1.5, 0],
           physics_ref={"bodies": rig, "gravity_mps2": zero,
                        "support_velocity_mps": [1, 0, 0] if who == "platform" else zero})
    overlap = {"entity_id": "wall", "position_m": [0, 1.5, .9]}
    refused = op("ragdoll", "rest", mode="fall", obstacles=[overlap])
    assert refused["status"] == "blocked" and refused["reason"] == "initial_overlap"
    assert op("inspect", "rest")["owner"] != "physics"
    ledgers = {}
    for who in ids:
        hit = {}
        if who in ("strike", "sampled", "joint"):
            hit = dict(event_id="hit:1", point_m=[0, 2, .9], impulse_ns=[2, 0, 0],
                       already_sampled=who == "sampled")
            if who == "joint":
                hit.update(impulse_ns=[0, 0, 3], point_m=[0, 1.5, .9])
        result = op("ragdoll", who, mode="fall", **hit)
        assert result["owner"] == "physics" and result["status"] == "fallen"
        ledgers[who] = result["ledger"]
    assert ledgers["rest"]["after"]["kinetic_j"] == 0
    assert ledgers["platform"]["after"]["linear_momentum"] == [2, 0, 0]
    assert ledgers["platform"]["after"]["kinetic_j"] == 1
    assert ledgers["strike"]["angular_impulse_nms"] == [0, 1.8, -4]
    assert ledgers["strike"]["after"]["linear_momentum"] == [2, 0, 0]
    assert ledgers["strike"]["after"]["kinetic_j"] == 3
    assert ledgers["sampled"]["after"]["kinetic_j"] == 0
    assert ledgers["joint"]["after"]["linear_momentum"] == [0, 0, 3]
    assert math.isclose(ledgers["joint"]["after"]["kinetic_j"], 1.5)
    assert op("ragdoll", "strike", mode="fall", event_id="hit:1",
              impulse_ns=[2, 0, 0])["status"] == "unchanged"
    door = {"entity_id": "door", "mode": "kinematic", "position_m": [0, 0, .9],
            "angular_velocity_radps": [0, 0, 2 * math.pi],
            "shape": {"kind": "box", "half_m": [1, .01, .9], "offset_m": [1, 0, 0]}}
    blocked = op("ragdoll", "rest", mode="recover", obstacles=[door], recovery_ticks=30)
    assert blocked["status"] == "blocked" and blocked["owner"] == "physics", blocked
    assert blocked["sweep"]["body_id"] == "door" and .2 < blocked["sweep"]["interval_s"][0] < .25
    start = op("ragdoll", "rest", mode="recover", obstacles=[], recovery_ticks=30)
    assert start["status"] == "recovering"
    actor = op("inspect", "rest", 15)
    assert actor["owner"] == "physics" and not actor["controller_enabled"]
    actor = op("inspect", "rest", 30)
    assert actor["owner"] != "physics" and actor["controller_enabled"]
    assert actor["ragdoll"]["exit_ledger"]["delta"]["mass_kg"] == -2
    assert actor["ragdoll"]["drive_work_j"] == 0
    assert op("inspect", "strike", 30)["ragdoll"]["bodies"][0]["angular_velocity_radps"] == [0, 0, -4]
    return {"entry": ledgers, "blocked": blocked, "recovery": start,
            "exit": actor["ragdoll"]["exit_ledger"], "owner_after": actor["owner"]}
