import json
import shlex
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import m3cli
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from tests.test_cli import invoke


class M3CliTests(unittest.TestCase):
    def test_examples_match_flags(self):
        for op in m3cli.COMMANDS:
            with self.subTest(op=op):
                sample = example(op)
                req = parse_flags(shlex.split(sample["cli"])[1:-1], "example")
                validate(req)
                self.assertEqual(req, sample["request"])

    @patch("b3d.core.dispatch", return_value={"revision": "a"})
    def test_same_request_via_three_transports(self, dispatch):
        with TemporaryDirectory() as folder:
            args = ["mesh", "cube", "--workspace", folder, "--scene", "Studio",
                    "--name", "陶瓷基座", "--dimensions", "[2,1,0.4]", "--base-revision", "a"]
            self.assertEqual(invoke(*args)[0], 0)
            req = dispatch.call_args.args[0]
            self.assertEqual(req["targets"], ["Studio"])
            self.assertEqual(req["parameters"]["dimensions"], [2, 1, 0.4])
            raw = json.dumps(req, ensure_ascii=False)
            data = Path(folder) / "cli.json"
            data.write_text(raw, encoding="utf-8-sig")
            for flags in (["--file", str(data)], ["--stdin"]):
                self.assertEqual(invoke("execute", *flags, stdin=raw)[0], 0)
                self.assertEqual(dispatch.call_args.args[0], req)

    def test_scene_and_camera_target_do_not_collide(self):
        req = parse_flags(["camera", "create", "--name", "Hero", "--scene", "Stage",
                           "--location", "[0,-5,2]", "--target", "[0,1,2]"], "test")
        validate(req)
        self.assertEqual(req["targets"], ["Stage"])
        self.assertEqual(req["parameters"]["target"], [0, 1, 2])

    def test_optional_parameters_and_types(self):
        for args, field, value in (
            ("api coverage --limit 5", "limit", 5),
            ("sim bake --scene S --run-id R --existing", "existing", True),
            ("render image --scene S --transparent false", "transparent", False),
            ("tool validate a.json", "file", "a.json"),
            ("tool run Road --scene S", "scene", "S"),
            ("material create --scene S --name M --color [0.2,1,0]", "color", [0.2, 1, 0]),
            ("material create --scene S --name M --color #23ffaa", "color", "#23ffaa"),
        ):
            with self.subTest(args=args):
                req = parse_flags(args.split(), "test")
                validate(req)
                self.assertEqual(req["parameters"][field], value)
        req = parse_flags("sim list --limit 3 --cursor next".split(), "test")
        validate(req)
        self.assertEqual(req["options"], {"limit": 3, "cursor": "next"})

    @patch("b3d.core.dispatch")
    def test_schema_rejects_bad_flags(self, dispatch):
        for line in (
            "mesh cube --name Box",
            "mesh cube --scene Studio --name Box --dimensions [1,2]",
            "api coverage --limit 0",
            "api set --scene Studio --name Cube --field location --value [true,0,1]",
            "render image --scene Studio --angle missing",
            "sim run --config 2",
            "tool validate a.json --file b.json",
        ):
            with self.subTest(line=line):
                code, packet = invoke(*line.split())
                self.assertEqual(code, 2, packet)
        dispatch.assert_not_called()

    def test_public_tool_search(self):
        manifest = Path(__file__).resolve().parents[1] / "examples/tools/road/manifest.json"
        with TemporaryDirectory() as root:
            def call(*args):
                code, packet = invoke(*args, "--workspace", root)
                self.assertEqual(code, 0, packet)
                return packet["result"]

            self.assertEqual(call("search", "road")["tools"], [])
            self.assertFalse((Path(root) / ".b3d").exists())
            call("workspace", "init", "M3")
            spec = call("tool", "register", str(manifest))["spec"]
            call("tool", "install", spec)
            for catalog in [call("search", "road"), call("capabilities")]:
                self.assertEqual(catalog["tools"][0]["spec"], spec)
                self.assertTrue(catalog["tools"][0]["active"])
