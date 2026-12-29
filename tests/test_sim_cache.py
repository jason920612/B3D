"""A08：時間前綴可驗證、程序數無關、調整局部衝量後續算。"""

import copy
import json
import unittest
from unittest.mock import patch

from b3d import B3DError, sim_physics
from b3d.sim_cache import run


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "fps": 24, "start": 1, "end": 120, "checkpoint_every": 24,
            "solver": "ballistic", "gravity": [0, 0, -9.81], "floor": 0, "seed": 42,
            "bodies": [
                {"name": name, "position": [x, 0, 3], "velocity": [1, 0, 0],
                 "radius": 0.3, "restitution": 0.8, "color": "#FF8800", "impulses": []}
                for name, x in (("B", 5), ("A", 0))
            ],
        }
        self.previous = json.loads(json.dumps(run(self.config)))

    def test_process_count_and_order_independence(self):
        self.config["bodies"].reverse()
        parallel = run(self.config, workers=2)
        self.assertEqual(parallel["digest"], self.previous["digest"])
        self.assertEqual(list(parallel["tracks"]), ["A", "B"])
        self.assertEqual(parallel["checkpoints"], self.previous["checkpoints"])

    def test_frame_73_restarts_only_affected_body_after_72(self):
        self.config["bodies"][1]["impulses"] = [{"frame": 73, "delta_v": [0, 0, 3]}]
        with patch.object(sim_physics, "step", wraps=sim_physics.step) as step:
            updated = run(self.config, self.previous)
        self.assertEqual([call.args[-1] for call in step.call_args_list], list(range(73, 121)))
        self.assertEqual(updated["reuse"]["A"], {"first_changed": 73, "resumed_from": 72})
        self.assertEqual(updated["reuse"]["B"], {"first_changed": None, "resumed_from": 120})
        original = self.previous["tracks"]["A"]
        self.assertEqual(updated["tracks"]["A"][:72], original[:72])
        self.assertNotEqual(updated["tracks"]["A"][72], original[72])
        replay = run(self.config)
        self.assertEqual(updated["tracks"], replay["tracks"])
        self.assertEqual(updated["digest"], replay["digest"])
        self.assertEqual(updated["checkpoints"], replay["checkpoints"])

    def test_nonphysical_change_and_checkpoint_retiming(self):
        self.config["bodies"][0]["color"] = "#224466"
        self.config["checkpoint_every"] = 40
        with patch.object(sim_physics, "step", side_effect=AssertionError("不應重算")):
            updated = run(self.config, self.previous)
        self.assertEqual(updated["digest"], self.previous["digest"])
        self.assertEqual([x["frame"] for x in updated["checkpoints"]["B"]], [40, 80, 120])

    def test_local_floor_is_independent(self):
        self.config["floor"] = 0.5
        self.config["bodies"][0]["floor"] = 0
        updated = run(self.config, self.previous)
        self.assertIsNone(updated["reuse"]["A"]["resumed_from"])
        self.assertEqual(updated["reuse"]["B"]["resumed_from"], 120)
        self.assertEqual(updated["digest"], run(self.config)["digest"])

    def test_changed_solver_or_corrupt_data_force_replay(self):
        for key in ("checkpoints", "tracks"):
            corrupt = copy.deepcopy(self.previous)
            corrupt[key]["A"][-1]["velocity"][0] = 100
            replay = run(self.config, corrupt)
            self.assertEqual(replay["digest"], self.previous["digest"])
            self.assertIsNone(replay["reuse"]["A"]["resumed_from"])
        self.config["solver"] = "symplectic"
        alternate = run(self.config, self.previous)
        self.assertNotEqual(alternate["solver_version"], self.previous["solver_version"])
        self.assertTrue(all(v["resumed_from"] is None for v in alternate["reuse"].values()))

    def test_non_aligned_start_and_extension(self):
        self.config.update(start=10, end=42)
        partial = run(self.config)
        self.assertEqual([cp["frame"] for cp in partial["checkpoints"]["B"]], [33, 42])
        self.config["end"] = 100
        self.config["bodies"][0]["impulses"] = [{"frame": 90, "delta_v": [-1, 0, 0]}]
        extended = run(self.config, partial)
        self.assertEqual(extended["reuse"]["B"], {"first_changed": 43, "resumed_from": 42})
        self.assertEqual(extended["digest"], run(self.config)["digest"])

    def test_invalid_workers(self):
        for workers in (-1, 0, True, 2.5):
            with self.assertRaises(B3DError):
                run(self.config, workers=workers)
