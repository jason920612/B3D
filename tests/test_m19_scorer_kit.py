"""Only exercise the research source package. Never compile candidate code here."""
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import zipfile

from scripts import m19_scorer_kit as kit


class ScorerKitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = kit.inputs()
        cls.raw = kit.bundle(cls.inputs)

    def test_git_snapshot_is_repeatable(self):
        self.assertEqual(kit.bundle(dict(reversed(list(self.inputs.items())))), self.raw)
        files = kit.inspect(self.raw)
        manifest = json.loads(files.pop("source.json"))
        self.assertEqual(files, self.inputs)
        self.assertEqual(len(manifest["native_files"]), 98)
        self.assertFalse(manifest["external_distribution"])
        self.assertTrue(kit.EXAMPLES <= files.keys())
        self.assertIn("b3d/m19scorervalidation.py", files)
        self.assertIn("game/vendor/nlohmann/LICENSE.MIT", files)

    def test_npc_host_includes_play_headers_without_the_play_module(self):
        headers = {"game/play/npc_intent.hpp", "game/play/npc_motion.hpp"}
        self.assertEqual({n for n in self.inputs if n.startswith("game/play/")}, headers)
        for path in headers:
            partial = self.inputs.copy()
            del partial[path]
            with self.subTest(missing=path), self.assertRaisesRegex(ValueError, "NATIVE_SOURCE"):
                kit.bundle(partial)

    def test_native_and_cli_pins(self):
        for key, code in (("game/npc/clearance/clearance.cpp", "NATIVE_SOURCE"),
                          ("b3d/m19source.py", "KIT_INPUTS"), ("local.env", "KIT_INPUTS")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, code):
                kit.bundle({**self.inputs, key: b"replaced"})

    def test_changed_outer_archive(self):
        with self.assertRaisesRegex(ValueError, "NONCANONICAL_ARCHIVE"):
            kit.inspect(self.raw + b"extra")
        for name, code in (("../outside", "INVALID_PATH"), ("B3D/M19SOURCE.PY", "DUPLICATE_PATH")):
            buf = io.BytesIO(self.raw)
            with zipfile.ZipFile(buf, "a") as z:
                z.writestr(name, b"data")
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, code):
                kit.inspect(buf.getvalue())

    def test_extract_without_checkout(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            archive = folder / "kit.zip"
            archive.write_bytes(self.raw)
            dest = folder / "本機 研究"
            tool = [sys.executable, "-I", "-B", kit.__file__]
            args = ["--archive", archive, "--destination", dest, "--sha256"]

            def call(*cmd):
                p = subprocess.run([*tool, *cmd], cwd=folder, capture_output=True)
                result = json.loads(p.stdout)
                self.assertEqual(p.returncode, 0 if result["success"] else 1)
                return result["success"]

            self.assertFalse(call("extract", *args, "0" * 64))
            self.assertFalse(dest.exists())
            self.assertTrue(call("extract", *args, kit.digest(self.raw)))
            row = dest / "README.md"
            row.write_text("retained", encoding="utf8")
            self.assertFalse(call("extract", *args, kit.digest(self.raw)))
            self.assertEqual(row.read_text(encoding="utf8"), "retained")
            self.assertFalse(call("build", "--archive", archive))
            self.assertEqual(archive.read_bytes(), self.raw)
            script = ("from b3d.m19source import source_tree,hashes,SCORER;"
                      "from b3d.m19state import digest;"
                      "print(digest(dict(modules=SCORER,files=hashes(source_tree(SCORER)))))")
            out = subprocess.check_output([sys.executable, "-B", "-E", "-s", "-c", script], cwd=dest)
            self.assertEqual(out.strip().decode(), kit.SOURCE_PIN)
