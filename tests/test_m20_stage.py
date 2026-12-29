"""M20 本機交接僅核驗與展開。使用不會執行的測試檔。"""
import hashlib
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from b3d import B3DError, m20_archive as archive
from b3d.m20_stage import stage


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Stage(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.index = self.root / "index.json"
        self.artifact = self.root / "cache.blob"
        self.target = self.root / "本機 測試"
        self.inputs = self.root / "payload"
        self.inputs.mkdir()
        (self.inputs / "說明.txt").write_bytes(b"test")
        self.package()

    def package(self, platform="linux-x64"):
        suffix = ".exe" if platform == "windows-x64" else ""
        self.exe = "b3d-sdk" + suffix
        (self.inputs / self.exe).write_bytes(b"#!test")
        self.row = archive.pack(self.inputs, self.artifact, "sdk", platform, {"plan_id": "sample"})
        self.row["filename"] = "sdk" + (".zip" if suffix else ".tar.gz")
        self.pin()

    def pin(self, *, rows=None, release=None, plan="sample"):
        index = {"packages": rows or [self.row], "plan_id": plan}
        canonical = json.dumps(index, separators=(",", ":"), sort_keys=True).encode()
        self.identity = index["release_id"] = release or digest(canonical)
        self.index.write_bytes(json.dumps(index, indent=2).encode())
        self.trusted = digest(self.index.read_bytes())

    def stage(self):
        return stage(self.index, self.trusted, self.row, self.artifact, self.target)

    def test_linux_and_read_only_reuse(self):
        mask = os.umask(0o077)
        try:
            params = self.stage()
        finally:
            os.umask(mask)
        self.assertEqual(params, dict(product="sdk", platform="linux-x64", release_id=self.identity,
                                     source=str(self.target), index_path=str(self.index),
                                     trusted_index_sha256=self.trusted, expected_release_id=None))
        def inventory():
            return {f: (f.stat().st_ino, f.stat().st_mtime_ns, f.stat().st_mode)
                    for f in self.target.rglob("*")}
        before = inventory()
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE((self.target / self.exe).stat().st_mode), 0o755)
            self.assertEqual(stat.S_IMODE((self.target / "說明.txt").stat().st_mode), 0o644)
        with patch("b3d.m20_stage.shutil.disk_usage", side_effect=AssertionError):
            self.assertEqual(self.stage(), params)
        self.assertEqual(inventory(), before)

    def test_low_space_after_verification_does_not_extract(self):
        space = [SimpleNamespace(free=self.artifact.stat().st_size), SimpleNamespace(free=100)]
        with patch("b3d.m20_stage.shutil.disk_usage", side_effect=space), \
             patch("b3d.m20_stage._extract", side_effect=AssertionError), \
             self.assertRaises(B3DError) as caught:
            self.stage()
        self.assertEqual(caught.exception.code, "RESOURCE_EXHAUSTED")
        self.assertEqual(caught.exception.details["available_bytes"], 100)
        self.assertGreater(caught.exception.details["required_bytes"], 100)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.root.glob(".b3d-stage-*")))

    def test_windows_zip(self):
        self.artifact = self.root / "cached-zip"
        self.package("windows-x64")
        self.assertEqual(self.stage()["platform"], "windows-x64")
        self.assertEqual((self.target / self.exe).read_bytes(), b"#!test")
        self.assertEqual(digest((self.target / "manifest.json").read_bytes()), self.row["manifest_digest"])

    def test_untrusted_index_wrong_identity_or_package(self):
        self.trusted = "0" * 64
        with self.assertRaises(ValueError):
            self.stage()
        self.pin(release="0" * 64)
        with self.assertRaises(ValueError):
            self.stage()
        self.pin(rows=[self.row, self.row])
        with self.assertRaises(ValueError):
            self.stage()
        self.pin(rows=[dict(self.row, filename="../bad")])
        with self.assertRaises(ValueError):
            self.stage()
        self.pin(plan="different")
        with self.assertRaises(ValueError):
            self.stage()
        self.pin()
        self.row["size"] = float(self.row["size"])
        with self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.target.exists())

    def test_tampered_download_even_when_destination_is_valid(self):
        self.stage()
        data = self.artifact.read_bytes()
        self.artifact.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        with self.assertRaises(ValueError):
            self.stage()
        self.assertEqual((self.target / self.exe).read_bytes(), b"#!test")

    def test_reject_extras_changes_and_missing_files_without_repair(self):
        self.stage()
        extra = self.target / "extra"
        extra.mkdir()
        with self.assertRaises(ValueError):
            self.stage()
        extra.rmdir()
        extra.write_bytes(b"user")
        with self.assertRaises(ValueError):
            self.stage()
        self.assertEqual(extra.read_bytes(), b"user")
        extra.unlink()
        original = self.target / self.exe
        original.write_bytes(b"wrong!")
        with self.assertRaises(ValueError):
            self.stage()
        self.assertEqual(original.read_bytes(), b"wrong!")
        original.unlink()
        with self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(original.exists())

    @unittest.skipIf(os.name == "nt", "POSIX permissions")
    def test_reject_mode_and_symlink(self):
        self.stage()
        entry = self.target / self.exe
        entry.chmod(0o644)
        with self.assertRaises(ValueError):
            self.stage()
        self.assertEqual(stat.S_IMODE(entry.stat().st_mode), 0o644)
        entry.unlink()
        entry.symlink_to(self.inputs / self.exe)
        with self.assertRaises(ValueError):
            self.stage()

    def test_swapped_path_after_verification(self):
        verify = archive.verify

        def swap(path, record):
            manifest = verify(path, record)
            self.artifact.rename(self.root / "previous")
            self.artifact.write_bytes(b"another file")
            return manifest
        with patch.object(archive, "verify", side_effect=swap), self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.target.exists())

    def test_extraction_checks_actual_materialized_bytes(self):
        members = archive._members
        seen = 0

        def replace(path, system):
            nonlocal seen
            seen += 1
            for name, mode, stream, size in members(path, system):
                if seen == 2 and name == self.exe:
                    from io import BytesIO
                    stream = BytesIO(b"x" * size)
                yield name, mode, stream, size
        with patch.object(archive, "_members", side_effect=replace), self.assertRaises(ValueError):
            self.stage()
        self.assertFalse(self.target.exists())
