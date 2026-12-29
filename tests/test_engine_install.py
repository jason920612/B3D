"""M5 獨立安裝的識別、版本替換及同摘要搬移。"""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, engine, forge_channel, store, studio
from b3d.engine_install import dispatch


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store.init(self.root, "External")
        self.exe = self.root / "engine" / "blender.exe"
        self.exe.parent.mkdir()
        self.exe.write_bytes(b"v1")
        self.enterContext(patch.dict(os.environ, B3D_CHANNEL="stable"))
        self.default = None
        self.enterContext(patch.object(engine, "probe_path", side_effect=self.probe))

    def probe(self, path=None):
        path = path or self.default
        if not path or not Path(path).is_file():
            return {"available": False, "reason": "missing"}
        return {"available": True, "version": "4.5.17", "mode": "headless",
                "engine_id": "official", "path": str(path),
                "build_id": "sha256:" + engine._digest(Path(path))}

    def call(self, op, **params):
        return dispatch(self.root, {"operation": "engine." + op, "parameters": params})

    def activate(self):
        registered = self.call("register", path=str(self.exe.parent))
        build = registered["build_id"]
        forge_channel.record_test(self.root, build, dict(build_id=build, passed=True, suite="smoke"))
        forge_channel.dispatch(self.root, dict(operation="engine.promote", parameters={"build_id": build}))
        return build

    def test_first_install_then_replaced_binary_never_falls_back(self):
        self.assertFalse(self.call("doctor")["available"])
        build = self.activate()
        self.assertTrue(self.call("doctor")["available"])
        self.exe.write_bytes(b"v2")
        self.assertEqual(self.call("doctor")["issues"][0]["code"], "REVISION_CONFLICT")
        replacement = self.call("register", path=str(self.exe))
        self.assertNotEqual(replacement["build_id"], build)
        self.assertFalse(replacement["validation"]["passed"])
        with patch.object(studio, "run_blender") as process, self.assertRaises(B3DError):
            studio.create(self.root, "target")
        process.assert_not_called()

    def test_exact_relocation_preserves_id_tampered_relocation_rejected(self):
        build = self.activate()
        moved = self.root / "other" / self.exe.name
        moved.parent.mkdir()
        self.exe.rename(moved)
        self.assertFalse(self.call("doctor")["available"])
        moved.write_bytes(b"v2")
        self.assertNotEqual(self.call("register", path=str(moved))["build_id"], build)
        self.assertFalse(self.call("doctor")["available"])
        moved.write_bytes(b"v1")
        self.assertEqual(self.call("register", path=str(moved))["build_id"], build)
        self.assertEqual(self.call("doctor")["path"], str(moved))

    def test_changed_during_blender_execution_never_publishes(self):
        self.activate()
        def changed(args, **kwargs):
            output = Path(args[-1])
            (output.parent.parent / "scene.blend").write_bytes(b"x" * 48)
            output.write_text(json.dumps({"objects": [], "results": []}), encoding="utf-8")
            self.exe.write_bytes(b"v2")
            return SimpleNamespace(returncode=0)
        with patch.object(studio.subprocess, "run", side_effect=changed), self.assertRaises(B3DError) as raised:
            studio.create(self.root, "changing")
        self.assertEqual(raised.exception.code, "REVISION_CONFLICT")
        with self.assertRaises(B3DError) as missing:
            studio.inspect(self.root, "changing")
        self.assertEqual(missing.exception.code, "NOT_FOUND")

    def test_relocate_saved_official_for_core_without_default(self):
        self.default = self.exe
        official = forge_channel.resolve(self.root, "official")
        with forge_channel._open(self.root) as db:
            forge_channel._save(db, official)
        moved = self.root / self.exe.name
        self.exe.rename(moved)
        result = self.call("register", path=str(moved))
        self.assertEqual(result["profile"], "official")
        self.assertTrue(result["validation"]["passed"])
        self.assertEqual(forge_channel.resolve(self.root, official["build_id"])["path"], str(moved))

    def test_manifest_rejects_mismatched_build_before_registration(self):
        runtime = self.root / "runtime"
        runtime.mkdir()
        copied = runtime / ("blender.exe" if os.name == "nt" else "blender")
        copied.write_bytes(b"v1")
        manifest = self.root / "manifest.json"
        manifest.write_text(json.dumps({"status": "succeeded", "build_id": "sha256:wrong",
            "executable_digest": "sha256:" + engine._digest(copied),
            "result": {"path": str(copied), "profile": "release", "source_digest": "x", "files": []}}))
        with self.assertRaises(B3DError) as raised:
            self.call("register", path=str(manifest))
        self.assertEqual(raised.exception.code, "REVISION_CONFLICT")
        with forge_channel._open(self.root) as db:
            self.assertFalse(db.execute("SELECT * FROM forge_builds").fetchall())


if __name__ == "__main__":
    unittest.main()
