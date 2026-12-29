"""M13-A02，以原生 M9 角色控制器檢查平台、末端鎖定及受阻後的步幅。"""
from math import dist, isclose


def check(call):
    skeleton = {"bones": [
        {"id": "root", "translation": [0, 0, 0]},
        {"id": "shoulder", "parent": "root", "translation": [0, 0, 1.4]},
        {"id": "elbow", "parent": "shoulder", "translation": [.3, 0, -.2]},
        {"id": "hand", "parent": "elbow", "translation": [.3, 0, .2]},
    ], "sockets": [{"id": "grip", "bone": "hand", "translation": [0, 0, 0]}]}
    graph = {"entry": "idle", "states": {"idle": {"rate": [0, 1]}, "walk": {"clip_index": 0}},
             "transitions": [{"from": "idle", "to": "walk", "input": "speed",
                              "op": "gt", "value": .5, "sync": True}]}
    compiled = call("animation.compile", {
        "skeleton_ref": skeleton, "binding_ref": {}, "graph_ref": graph,
        "clip_refs": [{"timebase": 30, "samples": [
            {"bones": {"root": {"translation": [i * .1, 0, 0]}}} for i in range(11)
        ]}],
    }, target="guard")
    digest = compiled["graph_digest"]
    physics = {"bodies": [
        {"entity_id": "lift", "mode": "kinematic", "position_m": [0, 0, -.1],
         "velocity_mps": [0, .3, 0], "shape": {"kind": "box", "half_m": [3, 3, .1]}},
        {"entity_id": "wall", "position_m": [.42, 0, 1.2],
         "shape": {"kind": "box", "half_m": [.05, 2, 1.2]}},
    ]}
    arm = {"id": "arm", "chain": ["shoulder", "elbow", "hand"],
           "target_m": [.6, 0, 1.4], "support_id": "lift", "pole": [0, 0, -1]}
    target = "motion13"
    base = {"entity_ids": ["guard"], "graph_digest": digest, "movement_owner": "animation"}
    rows = []

    def play(tick, inputs):
        call("animation.play", dict(base, tick=tick, action="start" if tick == 1 else "set",
                                    inputs=inputs), target=target)

    def step(tick):
        actor = call("animation.inspect", {"entity_ids": ["guard"], "tick": tick},
                     target=target)["actors"]["guard"]
        pose = actor["pose"]
        ik = pose["ik"]["arm"]
        motion = pose["motion"]
        assert all(isclose(length, .13**.5, abs_tol=1e-8) for length in ik["lengths_m"])
        assert dist(pose["sockets"]["grip"], ik["end_m"]) < 1e-8
        assert motion["grounded"] and motion["support_id"] == "lift"
        assert isclose(motion["applied_delta"][1], .005, abs_tol=1e-6)
        rows.append({"tick": tick, "grip": pose["sockets"]["grip"], "ik": ik, "motion": motion})
        return pose

    play(1, {"physics": physics, "speed": 0,
             "ik": [dict(arm, weight=0)]})
    p1 = step(1)
    play(2, {"ik": [dict(arm, weight=1)]})
    p2 = step(2)
    jump = dist(p1["sockets"]["grip"], p2["sockets"]["grip"])
    assert jump <= .01 and p2["ik"]["arm"]["residual_m"] < 1e-6
    play(3, {"speed": 1,
             "ik": [dict(arm, support_id="", target_m=[1.5, 0, 1.4])]})
    p3 = step(3)
    assert p3["node"] == "walk" and p3["ik"]["arm"]["residual_m"] > .7
    assert isclose(p3["motion"]["intent"]["root_delta"][0], .05, abs_tol=1e-8)
    step(4)
    blocked = step(5)["motion"]
    assert blocked["blocked_delta"][0] > .049
    play(6, {"body_updates": {"wall": [4, 0, 1.2]}})
    free = step(6)["motion"]
    assert isclose(free["applied_delta"][0], .05, abs_tol=1e-6)
    chain = {"id": "reach", "chain": ["root", "shoulder", "elbow", "hand"],
             "target_m": [.5, .2, 1.2], "iterations": 16}
    play(7, {"ik": [chain]})
    reach = call("animation.inspect", {"entity_ids": ["guard"], "tick": 7},
                 target=target)["actors"]["guard"]["pose"]["ik"]["reach"]
    assert reach["solver"] == "fabrik" and reach["iterations"] <= 16
    assert reach["residual_m"] < .001
    assert dist(reach["lengths_m"], [1.4, .13**.5, .13**.5]) < 1e-8
    call("animation.compile", {
        "skeleton_ref": skeleton, "binding_ref": {}, "clip_refs": [{"samples": [{}]}],
        "graph_ref": {"nodes": [{"id": "a", "inputs": ["b"]}, {"id": "b", "inputs": ["a"]}]},
    }, error="INVALID_ARGUMENT")
    return {"id": "M13-A02", "jump_m": jump, "ticks": rows, "reach": reach}
