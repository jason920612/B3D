"""Exercise the compiled no-admin installer in an isolated user-writable directory."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile


ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / "packaging" / "installer" / "setup.exe"


@unittest.skipUnless(os.name == "nt", "Windows installer")
class InstallerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        subprocess.run([sys.executable, SETUP.with_name("build.py")], check=True, capture_output=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "安裝 CLI" / "B3D"

    def run_setup(self, *args, success=True):
        proc = subprocess.run([SETUP, "-Destination", self.dest, *args],
                              capture_output=True, encoding="utf-8", cwd=self.root)
        result = json.loads(proc.stdout)
        self.assertEqual(success, proc.returncode == 0, (result, proc.stderr))
        self.assertEqual(success, result["success"])
        return result

    def package(self, edition="core", *, broken=False, folder=False, extra=None, version="0.5.0"):
        files = {"b3d.exe": b"binary" + edition.encode(), "b3d.cmd": b"launcher",
                 "docs/說明.md": b"data", "tools/a.json": b"{}"}
        if extra:
            files.update(extra)
        doc = dict(format_version=1, product="B3D", platform="windows-x64", version=version, edition=edition,
                   files=[dict(path=name, size=len(value), sha256=hashlib.sha256(value).hexdigest())
                          for name, value in files.items()])
        if broken:
            files["docs/說明.md"] = b"lost"
        files["manifest.json"] = json.dumps(doc).encode()
        result = self.root / (edition + ("-dir" if folder else ".zip"))
        if folder:
            for name, value in files.items():
                (result / name).parent.mkdir(parents=True, exist_ok=True)
                (result / name).write_bytes(value)
        else:
            with zipfile.ZipFile(result, "w", compression=zipfile.ZIP_DEFLATED) as output:
                for name, value in files.items():
                    output.writestr(name, value)
        return result

    def test_install_upgrade_rollback_verify_remove(self):
        first = self.run_setup("-Package", self.package())
        self.assertTrue(Path(first["launcher"]).is_file())
        self.assertEqual(first["active"], self.run_setup("-Action", "Verify")["active"])
        second = self.run_setup("-Package", self.package("full", folder=True, version="0.6.0"))
        self.assertEqual([second["active"], first["active"]], self.run_setup("-Action", "List")["releases"])
        self.assertEqual(first["active"], self.run_setup("-Action", "Rollback")["active"])
        self.assertEqual(second["active"], self.run_setup("-Action", "Switch", "-Release", second["active"])["active"])
        # A locally edited file, an extra project and top-level content must survive.
        app = Path(second["executable"]).parent
        extra = app / "專案.blend"
        extra.write_bytes(b"mine")
        edited = app / "docs/說明.md"
        edited.write_bytes(b"my edits")
        personal = self.dest / "my file"
        personal.write_bytes(b"personal")
        self.run_setup("-Action", "Verify", success=False)
        self.assertEqual(first["active"], self.run_setup("-Action", "Remove", "-Release", second["active"])["active"])
        self.assertIsNone(self.run_setup("-Action", "Remove")["active"])
        for item in (second["executable"], first["executable"], first["launcher"]):
            self.assertFalse(Path(item).exists())
        self.assertEqual(b"mine", extra.read_bytes())
        self.assertEqual(b"my edits", edited.read_bytes())
        self.assertEqual(b"personal", personal.read_bytes())

    def test_damaged_zip_is_never_activated(self):
        first = self.run_setup("-Package", self.package())
        self.run_setup("-Package", self.package("full", broken=True), success=False)
        self.assertEqual(first["active"], self.run_setup("-Action", "Verify")["active"])
        archive = self.package("full")
        Path(str(archive) + ".sha256").write_text("0" * 64)
        self.run_setup("-Package", archive, success=False)
        self.assertEqual([first["active"]], self.run_setup("-Action", "List")["releases"])
        self.assertEqual([first["active"]], [d.name for d in (self.dest / "releases").iterdir()])

    def test_invalid_paths_and_unowned_launchers(self):
        self.run_setup("-Package", self.package(extra={"../outside": b"not installed"}), success=False)
        self.assertFalse((self.dest / "releases" / "outside").exists())
        launcher = self.dest / "b3d.cmd"
        launcher.write_text("personal")
        self.run_setup("-Package", self.package(), success=False)
        self.run_setup("-Action", "Remove", success=False)
        self.assertEqual("personal", launcher.read_text())

    def test_in_use_release_preserves_all_versions(self):
        old = self.run_setup("-Package", self.package())
        active = self.run_setup("-Package", self.package("full"))
        with Path(old["executable"]).open("rb"):
            self.run_setup("-Action", "Remove", success=False)
        self.assertEqual(active["releases"], self.run_setup("-Action", "Verify")["releases"])
        self.assertTrue(Path(old["executable"]).is_file())
        self.assertTrue(Path(active["executable"]).is_file())
        self.run_setup("-Action", "Remove")
