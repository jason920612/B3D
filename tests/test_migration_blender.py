import json
import os
from pathlib import Path
import tempfile
import unittest

from b3d import B3DError, engine
from b3d.migration_blender import preflight, convert, _verify


ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / "demo/m4/core"
OFFICIAL = ROOT / ".runtime/blender/blender.exe"


class MigrationGuards(unittest.TestCase):
    def test_no_implicit_source_or_overwrite(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "model.blend"
            path.write_bytes(b"not modified")
            with self.assertRaises(B3DError) as exc:
                preflight(path, None, OFFICIAL)
            self.assertEqual(exc.exception.code, "MISSING_DEPENDENCY")
            with self.assertRaises(B3DError):
                convert(path, None, None, path, allow_bake=True)
            self.assertEqual(path.read_bytes(), b"not modified")

    def test_reopen_rejects_changed_permanent_id(self):
        plan = dict(frame=1, start=1, end=1, fps=24, camera=None, unit="METRIC", scale=1, renderer="CYCLES",
                    nodes=[], files=[], objects=[dict(name="Box", id="a", type="MESH")])
        with self.assertRaises(B3DError) as exc:
            _verify(plan, dict(plan, objects=[dict(name="Box", id="b", type="MESH")]), [])
        self.assertEqual(exc.exception.details["field"], "id")

    @unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1" and (CORE / "report.json").is_file()
                         and OFFICIAL.is_file(), "需要本機 M4 核心驗收工作區及官方引擎")
    def test_real_bake_requires_consent_and_retains_inputs(self):
        report = json.loads((CORE / "report.json").read_text("utf-8"))
        src = Path(report["steps"]["fixed-build"]["path"])
        original = CORE / "road.blend"
        digest = engine._digest(original)
        official = dict(path=str(OFFICIAL), build_id="sha256:" + engine._digest(OFFICIAL))
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "烘焙 副本.blend"
            plan = preflight(original, src, official)
            self.assertFalse(plan["compatible"])
            self.assertTrue(plan["can_bake"])
            self.assertEqual(plan["missing_nodes"], ["GeometryNodeB3DRoad"])
            with self.assertRaises(B3DError) as exc:
                convert(original, src, official, path, plan=plan)
            self.assertEqual(exc.exception.code, "INCOMPATIBLE_ENGINE")
            self.assertFalse(path.exists())
            result = convert(original, src, official, path, plan=plan, allow_bake=True)
            self.assertEqual(result["baked"], ["B3D Road"])
            data = result["verified"]
            road, = data["objects"]
            self.assertEqual((road["vertices"], road["faces"], road["area"]), (8, 3, 252))
            self.assertNotIn("GeometryNodeB3DRoad", data["nodes"])
            provenance = json.loads(data["provenance"]["B3D Road"])
            self.assertEqual(provenance["source_sha256"], digest)
            self.assertEqual(provenance["inputs"]["Lanes"], 3)
            self.assertEqual(engine._digest(original), digest)
            self.assertEqual(engine._digest(path), result["output_sha256"])
