import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
import unittest
from unittest.mock import patch

from b3d import __version__, m5cli, store
from b3d.cli import main, parse_flags, validate
from tests.test_cli import invoke


class ReleaseCliTests(unittest.TestCase):
    def test_world_tool_numeric_parameter_via_flags_and_stdin(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        source = str(examples / "world-tools/world.json")
        with TemporaryDirectory() as folder:
            def call(*args):
                code, packet = invoke(*args, "--workspace", folder)
                self.assertEqual(code, 0, packet)
                return packet["result"]

            call("workspace", "init", "M5")
            tool = call("tool", "register", str(examples / "tools/road/manifest.json"))
            call("tool", "install", tool["spec"])
            args = ["world", "plan", "boulevard", "--file", source, "--workspace", folder]
            req = parse_flags([*args, "--set", "width_m=6"], "width")
            for command, data in (([*args, "--set", "width_m=6"], ""),
                                  (["execute", "--stdin"], json.dumps(req))):
                code, packet = invoke(*command, stdin=data)
                self.assertEqual(code, 0, packet)
                with closing(store.connect(Path(folder))) as db:
                    model = store.plan(db, packet["result"]["plan_id"])["model"]
                    self.assertAlmostEqual(model["world_tools"][0]["mesh"]["area"], 600)
            for bad in ("absent=7", "width_m=true", "width_m=-5"):
                self.assertEqual(invoke(*args, "--set", bad)[0], 2)

    def test_version_switch_and_asset_option(self):
        with patch("sys.stdout", io.StringIO()) as text:
            self.assertEqual(main(["--version"]), 0)
            self.assertEqual(text.getvalue().strip(), "B3D " + __version__)
        for flag in ("--version", "version"):
            code, packet = invoke(flag)
            self.assertEqual(code, 0)
            self.assertEqual(packet["result"], {"version": __version__, "protocol": "1.0"})
        req = parse_flags(["asset", "link", "paint", "--object-id", "A", "--version", "v2"], "q")
        validate(req)
        self.assertEqual(req["parameters"]["version"], "v2")

    @staticmethod
    def package(root):
        files = []
        for name in ("b3d.exe", ".runtime/python/python.exe", "b3d/cli.py", "examples/sample.json"):
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"ok")
            files.append({"path": name, "size": 2, "sha256": hashlib.sha256(b"ok").hexdigest()})
        manifest = {"format_version": 1, "product": "B3D", "edition": "core",
                    "version": __version__, "files": files}
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return manifest

    def test_manifest_integrity_and_external_engine(self):
        with TemporaryDirectory() as temp, patch("b3d.engine_install.dispatch") as probe:
            root = Path(temp).resolve()
            self.package(root)
            probe.return_value = {"available": True, "origin": "external", "version": "4.5.18",
                                  "path": "/custom/blender.exe", "issues": [], "actions": []}
            with patch.object(m5cli, "ROOT", root):
                code, packet = invoke("doctor", "--verify", "--engine", "official")
                self.assertEqual(code, 0, packet)
                report = packet["result"]
                self.assertTrue(report["ok"])
                self.assertEqual(report["edition"], "core")
                self.assertTrue(report["package"]["verified"])
                self.assertIn("/custom/blender.exe", m5cli.format_report(report))
                self.assertEqual(probe.call_args.args[1]["parameters"], {"engine": "official"})
                (root / "examples/sample.json").write_bytes(b"no")
                code, packet = invoke("doctor", "--verify")
                self.assertEqual(code, 0)
                self.assertFalse(packet["result"]["ok"])
                self.assertEqual(packet["result"]["issues"][0]["details"]["path"], "examples/sample.json")
                probe.assert_called_once()

    def test_manifest_must_include_full_engine_and_reject_parent_paths(self):
        with TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            manifest = self.package(root)
            manifest["edition"] = "full"
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(m5cli._package(root, False)[1][0]["code"], "MISSING_ENTRY")
            manifest["files"][0]["path"] = "../not-in-package"
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            self.assertEqual(m5cli._package(root, True)[1][0]["code"], "INVALID_MANIFEST")

    def test_flags_reach_correct_migration_and_engine_dispatch(self):
        for module, words, args in (
            ("migration", ["workspace", "migrate", "--engine", "official", "--path", "./copy", "--allow-bake"],
             {"engine": "official", "path": "./copy", "allow_bake": True}),
            ("engine_install", ["engine", "register", "--path", "D:/Blender/blender.exe"],
             {"path": "D:/Blender/blender.exe"}),
        ):
            with self.subTest(module=module), patch(f"b3d.{module}.dispatch", return_value={}) as dispatcher:
                code, packet = invoke(*words)
                self.assertEqual(code, 0, packet)
                self.assertEqual(dispatcher.call_args.args[1]["parameters"], args)
