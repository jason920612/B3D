"""一般場景的發布與讀取隔離。"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, store, studio

STEP = {"operation": "mesh.cube", "parameters": {"name": "Cube", "size": 1.0}}
INFO = {"engine_id": "test", "version": "4.5", "mode": "headless", "build_id": "test"}


def fake(scene_id, steps, directory, **kw):
    if not kw["readonly"]:
        (directory / "scene.blend").write_bytes(b"test" * 100)
    return {"scene_id": scene_id, "objects": [], "results": [
        {"path": str(directory / "shot.png")} for _ in steps]}


class StudioTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store.init(self.root, "test")
        self.enterContext(patch.object(studio.engine, "_require", return_value=INFO))
        self.runner = self.enterContext(patch.object(studio, "run_blender", side_effect=fake))

    def test_atomic_batch_and_snapshot(self):
        spec = self.root / "spec.json"
        spec.write_text(json.dumps({"steps": [STEP, STEP]}), encoding="utf-8")
        old = studio.dispatch(self.root, {"operation": "scene.create",
                            "parameters": {"name": "A", "file": str(spec)}})
        self.assertEqual(self.runner.call_count, 1)
        self.assertEqual(studio.inspect(self.root, "A"), old)
        studio.create(self.root, "B")
        result = studio.apply(self.root, "A", [STEP], base_revision=old["revision"],
                              provenance={"tool": "mesh@1"})
        self.assertEqual(studio.inspect(self.root, "A", old["revision"]), old)
        self.assertEqual(studio.inspect(self.root, "/scenes/A")["source"]["provenance"],
                         {"tool": "mesh@1"})
        self.assertNotEqual(result["artifacts"]["blend"], old["artifacts"]["blend"])
        self.assertEqual(len(studio.list_scenes(self.root)["items"]), 2)
        with self.assertRaises(B3DError) as err:
            studio.apply(self.root, "A", [STEP], base_revision=old["revision"])
        self.assertEqual(err.exception.code, "REVISION_CONFLICT")

    def test_competing_cli(self):
        studio.create(self.root, "A")

        def concurrent(*args, **kwargs):
            with patch.object(studio, "run_blender", side_effect=fake):
                studio.apply(self.root, "A", [STEP], provenance={"actor": "first"})
            return fake(*args, **kwargs)
        self.runner.side_effect = concurrent
        with self.assertRaises(B3DError) as err:
            studio.apply(self.root, "A", [STEP])
        self.assertEqual(err.exception.code, "REVISION_CONFLICT")
        self.assertTrue(Path(err.exception.details["candidate"]).is_file())
        self.assertEqual(studio.inspect(self.root, "A")["source"]["provenance"]["actor"], "first")

    def test_preflight_validation(self):
        for name in ("", "bad/name", "city_main", "../x"):
            with self.assertRaises(B3DError):
                studio.create(self.root, name)
        with self.assertRaises(B3DError):
            studio.create(self.root, "A", steps=[dict(STEP, targets=3)])
        with self.assertRaises(B3DError) as err:
            studio.create(self.root, "A", steps=[STEP, {
                "operation": "api.set", "targets": ["Other"],
                "parameters": {"name": "Cube", "field": "location", "value": [2, 0, 0]}}])
        self.assertEqual(err.exception.details["step_index"], 1)
        with self.assertRaises(B3DError):
            studio.create(self.root, "A", provenance={"bad": float("nan")})
        self.runner.assert_not_called()

    def test_modified_original_rejected(self):
        old = studio.create(self.root, "A")
        Path(old["artifacts"]["blend"]).write_bytes(b"external")
        with self.assertRaises(B3DError) as err:
            studio.apply(self.root, "A", [STEP])
        self.assertEqual(err.exception.code, "MISSING_DEPENDENCY")
        self.assertEqual(self.runner.call_count, 1)

    def test_failed_stage(self):
        old = studio.create(self.root, "A")
        self.runner.side_effect = B3DError("EXECUTION_FAILED", "失敗")
        with self.assertRaises(B3DError):
            studio.apply(self.root, "A", [STEP])
        self.assertEqual(studio.inspect(self.root, "A"), old)


@unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
class StudioIntegrationTests(unittest.TestCase):
    def test_real_rollback_and_readonly(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store.init(root, "real")
            old = studio.create(root, "建築", steps=[STEP])
            self.assertEqual(old["objects"][0]["dimensions"], [1, 1, 1])
            probe = {"operation": "api.get", "parameters": {"name": "Cube", "field": "dimensions"}}
            observed = studio.apply(root, "建築", [probe])
            self.assertEqual(observed["scene_revision"], old["scene_revision"])
            self.assertEqual(observed["objects"][0]["id"], old["objects"][0]["id"])
            with self.assertRaises(B3DError) as err:
                studio.apply(root, "建築", [
                    {"operation": "mesh.cube", "parameters": {"name": "two"}},
                    {"operation": "api.get", "parameters": {"name": "absent"}}])
            self.assertEqual(err.exception.details["step_index"], 1)
            self.assertEqual(studio.inspect(root, "建築"), old)
