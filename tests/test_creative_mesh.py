"""Blender 實機驗證公尺尺寸、語意選面、接觸與失敗保護。"""
import os
from pathlib import Path
import tempfile
import unittest

from b3d import B3DError, studio


@unittest.skipUnless(os.environ.get("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
class MeshTests(unittest.TestCase):
    def run_steps(self, steps):
        with tempfile.TemporaryDirectory() as tmp:
            operations = [{"operation": op, "parameters": p} for op, p in steps]
            return studio.run_blender("Gallery", operations, Path(tmp))

    def test_surface(self):
        data = self.run_steps([
            ("mesh.cube", {"name": "Table", "dimensions": [2, 1, .1], "location": [0, 0, .95]}),
            ("mesh.bevel", {"name": "Table", "width": .02, "segments": 3}),
            ("select.faces", {"name": "Table", "direction": "up", "tolerance": .1}),
            ("mesh.cylinder", {"name": "Vase", "location": [.2, .1, 2], "radius": .1, "depth": .5}),
            ("mesh.sphere", {"name": "Other", "location": [4, 3, 2]}),
            ("spatial.place", {"name": "Vase", "on": "Table"}),
            ("spatial.distance", {"name": "Vase", "other": "Table"}),
            ("mesh.data", {"name": "Patch", "vertices": [[0, 0, 0], [0, 1, 0], [1, 1, 0]],
                           "faces": [[0, 1, 2]], "smooth": True}),
        ])
        cube, bevel, selected, vase, other, placed, distance, triangle = data["results"]
        self.assertGreater(bevel["faces"], cube["faces"])
        self.assertEqual(selected["face_ids"], [placed["face_id"]])
        self.assertGreater(selected["faces"][0]["area"], 1.8)
        self.assertEqual(vase["id"], placed["id"])
        self.assertAlmostEqual(placed["bounds"]["min"][2], 1., places=5)
        self.assertAlmostEqual(distance["distance"], 0., places=5)
        self.assertAlmostEqual(placed["location"][0], .2)
        self.assertEqual((triangle["vertices"], triangle["faces"]), (3, 1))
        self.assertEqual(other["location"], next(x["location"] for x in data["objects"]
                                                 if x["name"] == "Other"))

    def test_invalid_face(self):
        with self.assertRaises(B3DError) as error:
            self.run_steps([("mesh.data", {"name": "Bad", "vertices": [[0, 0, 0]] * 3,
                                           "faces": [[0, 1, 3]]})])
        self.assertEqual(error.exception.code, "INVALID_ARGUMENT")

    def test_no_support(self):
        with self.assertRaises(B3DError) as error:
            self.run_steps([("mesh.cube", {"name": "Support"}),
                            ("mesh.cube", {"name": "Offset", "location": [5, 0, 3]}),
                            ("spatial.place", {"name": "Offset", "on": "Support"})])
        self.assertEqual(error.exception.code, "INVALID_ARGUMENT")
