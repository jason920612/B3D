"""Blender 接入測試。B3D_TEST_BLENDER=1 可另外執行真正的背景建置與拍攝。"""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, engine


class EngineTests(unittest.TestCase):
    def test_explicit_missing_engine_does_not_fall_back(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, B3D_BLENDER=str(Path(folder) / "missing")):
                self.assertFalse(engine.probe()["available"])
                with self.assertRaises(B3DError) as failure:
                    engine.build({}, Path(folder))
                self.assertEqual(failure.exception.code, "CAPABILITY_UNAVAILABLE")

    def test_changed_engine_cannot_start(self):
        with patch.object(engine, "probe", return_value={"available": True, "build_id": "new"}):
            with self.assertRaises(B3DError) as failure:
                engine.build({"engine": {"build_id": "old"}}, Path("unused"))
        self.assertEqual(failure.exception.code, "REVISION_CONFLICT")

    def test_incomplete_preview_is_not_published(self):
        def incomplete(info, directory, command, **kwargs):
            command[1].write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 256)

        with tempfile.TemporaryDirectory() as folder:
            preview = Path(folder) / "preview.png"
            blend = Path(folder) / "scene.blend"
            blend.touch()
            with patch.object(engine, "_require", return_value={}), patch.object(engine, "_run", incomplete):
                with self.assertRaises(B3DError) as failure:
                    engine.capture(blend, preview, "top")
            self.assertEqual(failure.exception.code, "EXECUTION_FAILED")
            self.assertFalse(preview.exists())

    def test_invalid_angle_rejected_before_launch(self):
        with self.assertRaises(B3DError) as failure:
            engine.capture(Path("scene.blend"), Path("view.png"), "unknown")
        self.assertEqual(failure.exception.code, "INVALID_ARGUMENT")

    @unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
    def test_real_build_reopen_and_top_view(self):
        from b3d import city

        source = Path(__file__).resolve().parents[1] / "examples" / "city" / "world.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        data["parameters"]["population"]["value"] = 200
        with tempfile.TemporaryDirectory() as folder:
            destination = Path(folder) / "城市 測試"
            destination.mkdir()
            output = engine.build(city.evaluate(data), destination)
            blend = Path(output["blend"])
            self.assertTrue(blend.is_file())
            self.assertTrue(output["engine"]["available"])
            before = engine._digest(blend)
            top = destination / "top.png"
            engine.capture(blend, top, "top")
            self.assertNotEqual(engine._digest(top), engine._digest(Path(output["preview"])))
            self.assertEqual(engine._digest(blend), before)


if __name__ == "__main__":
    unittest.main()
