"""M4 指令分流及引擎能力驗收。"""

import os
from pathlib import Path
import tempfile
import unittest

from b3d import B3DError, creative_api, native, studio, store


class RoadOperationTests(unittest.TestCase):
    def test_road_contracts_are_distinct(self):
        for op, param in (("mesh.road", "lanes"), ("geometry.road", "segments")):
            with self.assertRaises(B3DError):
                native.validate_step({"operation": op, "parameters": {"name": "Road", param: 2}})
            self.assertNotIn(op, native.READ_ONLY)

    def test_discovery_requires_capability(self):
        for kind, identifier, op in (("operator", "mesh.b3d_road", "mesh.road"),
                                     ("rna", "GeometryNodeB3DRoad", "geometry.road")):
            env = {"build": "unknown", "mode": "headless"}
            self.assertFalse(creative_api._entry(kind, identifier, env)["supported"])
            env["road_capabilities"] = [identifier]
            row = creative_api._entry(kind, identifier, env)
            self.assertEqual(row["paths"], [op])
            self.assertFalse(row["verified"])

    @unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
    def test_engine_result_matches_coverage_and_preserves_previous_version(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store.init(root, "roadchecks")
            probe = {"operation": "api.coverage", "parameters": {"query": "b3d"}}
            state = studio.create(root, "Site", steps=[probe])
            available = state["results"][0]["environment"]["road_capabilities"]
            for op, key in (("mesh.road", "mesh.b3d_road"), ("geometry.road", "GeometryNodeB3DRoad")):
                step = {"operation": op, "parameters": {"name": op}}
                if key in available:
                    state = studio.apply(root, "Site", [step])
                    result = state["results"][0]
                    self.assertEqual(result["native"], key)
                    self.assertGreater(result["area"], 0)
                else:
                    with self.assertRaises(B3DError) as denied:
                        studio.apply(root, "Site", [step])
                    self.assertEqual(denied.exception.code, "CAPABILITY_UNAVAILABLE")
                    self.assertEqual(denied.exception.details["identifier"], key)
                    self.assertEqual(studio.inspect(root, "Site")["revision"], state["revision"])
