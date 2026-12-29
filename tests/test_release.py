"""M5 發行清單、固定封裝順序及資料隔離驗收。"""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile
from scripts import release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.stage = self.home / "B3D 測試"
        self.stage.mkdir()
        self.file = self.stage / "歡迎.md"
        self.file.write_bytes(b"hello")

    def test_fixed_manifest_and_archive(self):
        records = []
        for name in ("one", "two"):
            data = release.manifest(self.stage, "core")
            self.assertEqual(data["files"], [{"path": "歡迎.md", "size": 5,
                                            "sha256": hashlib.sha256(b"hello").hexdigest()}])
            target = self.home / (name + ".zip")
            release.archive_stage(self.stage, target, data)
            with ZipFile(target) as z:
                self.assertEqual(json.loads(z.read("manifest.json")), data)
                self.assertEqual(z.read("歡迎.md"), b"hello")
            records.append(target.read_bytes())
            self.assertEqual(target.with_suffix(".zip.sha256").read_text().split()[0],
                             release.digest(target))
            self.file.touch()
        self.assertEqual(*records)

    def test_drift_rejected(self):
        data = release.manifest(self.stage, "full")
        self.file.write_bytes(b"other")
        with self.assertRaises(ValueError):
            release.archive_stage(self.stage, self.home/"drift.zip", data)

    def test_reject_user_state(self):
        (self.stage / ".b3d").mkdir()
        (self.stage / ".b3d/state.sqlite").touch()
        with self.assertRaises(ValueError):
            release.manifest(self.stage, "core")

    def test_content_scope(self):
        for name in ("b3d/cli.py", "b3d/secret.txt", "docs/M5_START.md", "demo/work.blend",
                     "b3d/__pycache__/core.pyc", "examples/start/secret.json", "scripts/private.py"):
            file = self.home / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        found = {p.relative_to(self.home).as_posix() for p in release.source_files(self.home)}
        self.assertTrue({"b3d/cli.py", "docs/M5_START.md", "examples/start/lighthouse.json",
                         "examples/world-tools/world.json"} <= found)
        self.assertFalse({"demo/work.blend", "b3d/secret.txt", "b3d/__pycache__/core.pyc",
                          "scripts/private.py", "examples/start/secret.json"} & found)
