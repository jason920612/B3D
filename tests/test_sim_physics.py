import copy
import json
import math
import unittest

from b3d import B3DError
from b3d.sim_physics import TOLERANCE, initial, normalize, step, version


class PhysicsTests(unittest.TestCase):
    def test_ballistic_gravity_and_checkpoint_identity(self):
        cfg = normalize({"fps": 24, "bodies": [{"position": [0, 0, 8]}]})
        body = cfg["bodies"][0]
        state = initial(cfg, body)
        for frame in range(2, 26):
            state = step(cfg, body, state, frame)
        self.assertAlmostEqual(state["position"][2], 8 - 9.81 / 2, delta=TOLERANCE)
        self.assertAlmostEqual(state["velocity"][2], -9.81, delta=TOLERANCE)
        self.assertAlmostEqual(state["position"][0], 1.0, delta=TOLERANCE)
        saved = json.loads(json.dumps(state))
        self.assertEqual(step(cfg, body, state, 26), step(cfg, body, saved, 26))
        self.assertEqual(state, saved)

    def test_hit_and_remaining_flight(self):
        cfg = normalize({"gravity": [0, 0, -8], "fps": 1, "floor": 1,
                         "bodies": [{"position": [0, 0, 3], "radius": 1, "restitution": 0.5}]})
        body = cfg["bodies"][0]
        state = step(cfg, body, initial(cfg, body), 2)
        # 半秒後首次接觸，餘下半秒恰好完成一次飛行，已第二次離地。
        self.assertEqual((state["position"][2], state["velocity"][2]), (2, 1))
        state = step(cfg, body, state, 3)
        self.assertEqual((state["position"][2], state["velocity"][2]), (2, 0))

    def test_floor_restitution_and_solver_versions(self):
        for kind in ("ballistic", "symplectic"):
            for e in (0, 0.8, 1):
                cfg = normalize({"solver": kind, "floor": -1,
                                 "bodies": [{"floor": 1, "restitution": e}]})
                self.assertEqual(version(cfg), f"{kind}@1.0.0")
                body = cfg["bodies"][0]
                state = initial(cfg, body)
                rebounded = False
                for frame in range(2, 121):
                    state = step(cfg, body, state, frame)
                    self.assertGreaterEqual(state["position"][2], 1.3)
                    rebounded |= state["velocity"][2] > 0
                self.assertEqual(rebounded, e > 0)

    def test_impulses_and_damping(self):
        config = {"gravity": [0, 0, 0], "fps": 1, "bodies": [{"damping": math.log(2),
                  "impulses": [{"frame": 3, "delta_v": [0, 4, 0]},
                               {"frame": 1, "delta_v": [1, 0, 0]}]}]}
        before = copy.deepcopy(config)
        cfg = normalize(config)
        self.assertEqual(cfg, normalize(cfg))
        self.assertEqual(config, before)
        body = cfg["bodies"][0]
        start = initial(cfg, body)
        self.assertEqual(start["velocity"], [2, 0, 0])
        mid = step(cfg, body, start, 2)
        self.assertEqual(mid["velocity"], [1, 0, 0])
        final = step(cfg, body, mid, 3)
        self.assertEqual(final["position"], [3, 4, 3])
        self.assertEqual(final["velocity"], [0.5, 2, 0])

    def test_invalid_inputs(self):
        event = {"frame": 2, "delta_v": [0, 0, 1]}
        bad = [{"solver": "other"}, {"fps": True}, {"gravity": [0, 0, math.nan]},
               {"checkpoint_every": 0}, {"start": 10, "end": 5}, {"bodies": []},
               {"seed": 1.5}, {"floor": 10**500}, {"bodies": [{"name": "a"}, {"name": "a"}]}]
        bad += [{"bodies": [body]} for body in [
            {"foo": 1}, {"position": [0, 0, 0]}, {"radius": 0}, {"color": "red"},
            {"velocity": [0, 0]}, {"restitution": 2}, {"damping": -1},
            {"floor": math.inf}, {"impulses": [event, event]}, {"impulses": [{"frame": 2}]}
        ]]
        for item in bad:
            with self.subTest(item=item), self.assertRaises(B3DError) as caught:
                normalize(item)
            self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")
            self.assertTrue(caught.exception.details["path"])
