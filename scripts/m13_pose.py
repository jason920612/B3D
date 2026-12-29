"""M13-A01、A05 原生 CLI 驗收。圖形裝置量測由渲染端另行提供。"""
import math


def check(call):
    samples = [
        {"seq": i, "timestamp": i / 30, "confidence": .95, "contacts": ["foot"],
         "bones": {"root": {"translation": [.01 * i, 0, 0]},
                   "hand": {"rotation": [0, 0, math.sin(i * math.pi / 8), math.cos(i * math.pi / 8)]}},
         "curves": {"brow": i / 10}}
        for i in (0, 2, 9, 10)
    ]
    source = dict(source_ref={"samples": samples[::-1] + [samples[0]]},
                  calibration_ref={"scale": 1}, timebase={"num": 30, "den": 1},
                  gap_policy={"max_gap": 2, "long_gap": "hold"})
    first = call("animation.capture", dict(source, overrides={"1": {"curves": {"brow": .8}}}), target="guard")
    take = call("animation.capture", dict(source, previous_take=first["take_digest"]), target="guard")
    assert take["quality"]["duplicates"] == 1
    assert take["gaps"] == [{"first": 1, "count": 1, "action": "interpolate"},
                            {"first": 3, "count": 6, "action": "hold"}]
    cleaned = take["clean_take"]["samples"]
    assert cleaned[1]["curves"]["brow"] == .8
    assert cleaned[1]["bones"]["root"]["translation"][0] == .01
    assert all(s["bones"] == cleaned[2]["bones"] for s in cleaned[3:9])
    results = {}
    for actor, length in (("short", .8), ("tall", 1.2)):
        skeleton = {
            "bones": [{"id": "root", "translation": [0, 0, length]},
                      {"id": "knee", "parent": "root", "translation": [.15, 0, -length/2]},
                      {"id": "foot", "parent": "knee", "translation": [-.15, 0, -length/2]},
                      {"id": "hand", "parent": "root", "translation": [0, 0, .4]}],
            "sockets": [{"id": "grip", "bone": "hand", "translation": [.1, 0, 0]}],
            "vertices": [{"position": [.1, 0, length + .4], "joints": [3], "weights": [1.],
                          "morphs": {"brow": [.01, 0, 0]}}],
        }
        config = dict(skeleton_ref=skeleton, clip_refs=[take["take_digest"]], graph_ref={},
                      binding_ref={"leg_ratio": length, "required": ["root", "foot", "hand"]},
                      face_ref={"channels": {"brow": {"min": 0., "max": 1.}}})
        built = call("animation.compile", config, target="guard")
        graph = built["graph_digest"]
        assert built["compiled"]["duration_ticks"] == 20
        ground = {"entity_id": "dock", "position_m": [0, 0, -.1],
                  "shape": {"kind": "box", "half_m": [4, 4, .1]}}
        chain = {"chain": ["root", "knee", "foot"], "pole": [1, 0, 0],
                 "target_m": [0, 0, 0], "support_id": "dock"}
        call("animation.play", {"entity_ids": [actor], "graph_digest": graph, "action": "start",
                                "movement_owner": "animation", "inputs": {"physics": {"bodies": [ground]},
                                "ik": [chain]}, "tick": 1}, target=actor)
        def at(tick):
            return call("animation.inspect", {"entity_ids": [actor], "tick": tick}, target=actor)["actors"][actor]
        states = [at(i) for i in range(1, 21)]
        trace = [s["pose"] for s in states]
        assert states[-1]["position_m"][0] > .04
        feet = [[a + b for a, b in zip(s["position_m"], p["bones"]["foot"]["translation"])]
                for s, p in zip(states, trace) if "foot" in p["contacts"]]
        assert len(feet) == 20
        slip = max(math.dist(feet[0], f) for f in feet)
        assert slip <= .02
        assert math.isclose(trace[1]["root_delta"][0], .005 * length)
        assert trace[2]["curves"]["brow"] == .8
        assert math.dist(trace[2]["sockets"]["grip"], [.1 / math.sqrt(2)] * 2 + [length + .4]) < 1e-9
        expected = [.108 / math.sqrt(2)] * 2 + [length + .4]
        err = math.dist(trace[2]["vertices"][0], expected)
        assert err <= .001
        draw = call("animation.inspect", {"entity_ids": [actor], "tick": 3,
                    "channels": ["graphics", "sockets"]}, target=actor)["actors"][actor]["pose"]
        assert draw["sockets"] == trace[2]["sockets"]
        comparison = draw["graphics"]
        assert comparison["vertex_count"] == len(trace[2]["vertices"])
        assert comparison["max_error_m"] <= .001
        assert math.dist(comparison["vertices"][0], expected) <= .001
        invalid = dict(config, skeleton_ref={"bones": skeleton["bones"][:3]})
        call("animation.compile", invalid, target="guard", error="INVALID_ARGUMENT")
        assert at(20)["graph_digest"] == graph
        results[actor] = {"graph_digest": graph, "contact_slip_world_m": slip,
                          "feet": feet, "brow": [p["curves"]["brow"] for p in trace],
                          "grip": trace[2]["sockets"]["grip"], "cpu_analytic_error_m": err,
                          "graphics": comparison}
    return {"take_digest": take["take_digest"], "gaps": take["gaps"], "guards": results,
            "gpu_comparison": "hardware" if all(item["graphics"]["hardware"] for item in results.values())
            else "software_fallback"}
