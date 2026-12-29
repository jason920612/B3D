"""檢查從確定性軌跡到一次性場景提交的資料邊界。"""

import unittest
from pathlib import Path
from unittest.mock import patch

from b3d import B3DError
from b3d.sim_bake import bake


class BakeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path("workspace")
        self.result = {
            "config": {"start": 72, "end": 73, "fps": 30,
                       "bodies": [{"name": "A", "radius": 0.5, "color": "#FF8030"},
                                  {"name": "B", "radius": 0.8, "color": "#80FF30"}]},
            "tracks": {name: [{"frame": f, "location": [x, 0, f - 70], "velocity": [0, 0, 30]}
                              for f in (72, 73)] for x, name in enumerate(("A", "B"))},
        }
        self.apply = self.enterContext(patch("b3d.studio", create=True)).apply

    def test_one_publication(self):
        source = {"simulation": {"run_id": "test"}}
        result = bake(self.root, "scene", self.result, base_revision="rev", provenance=source)
        self.assertIs(result, self.apply.return_value)
        self.apply.assert_called_once()
        args, kwargs = self.apply.call_args
        self.assertEqual((self.root, "scene"), args[:2])
        self.assertEqual({"base_revision": "rev", "provenance": source}, kwargs)
        steps = args[2]
        self.assertEqual([s["operation"] for s in steps],
                         ["mesh.sphere", "material.create", "animation.track"] * 2
                         + ["animation.timeline"])
        self.assertEqual(steps[-1]["parameters"],
                         {"start": 72, "end": 73, "fps": 30, "frame": 72})
        self.assertEqual(steps[3]["parameters"],
                         {"name": "B", "radius": 0.8, "location": [1, 0, 2]})
        self.assertEqual(steps[4]["parameters"]["color"], "#80FF30")
        self.assertEqual(steps[4]["parameters"]["object"], "B")
        self.assertNotEqual(steps[1]["parameters"]["name"], steps[4]["parameters"]["name"])

    def test_existing_objects_only_replace_location(self):
        bake(self.root, "scene", self.result, create_bodies=False)
        steps = self.apply.call_args.args[2]
        self.assertEqual([s["operation"] for s in steps],
                         ["animation.track", "animation.track", "animation.timeline"])
        self.assertEqual(steps[0]["parameters"], {
            "name": "A", "frames": [{"frame": 72, "location": [0, 0, 2]},
                                    {"frame": 73, "location": [0, 0, 3]}],
            "interpolation": "LINEAR", "replace_location": True,
        })

    def test_incomplete_track_never_reaches_scene(self):
        for samples in ([], self.result["tracks"]["A"][::-1],
                        [{"frame": f, "location": [0, 0, float("nan")]} for f in (72, 73)]):
            self.result["tracks"]["B"] = samples
            with self.assertRaises(B3DError) as error:
                bake(self.root, "scene", self.result)
            self.assertEqual(error.exception.code, "INVALID_ARGUMENT")
        self.apply.assert_not_called()
