import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d.cli import parse_flags, validate
from b3d.discovery import COMMANDS, example
from tests.test_cli import invoke


class M2CliTests(unittest.TestCase):
    @patch("b3d.engine.probe", return_value={"available": True})
    def test_gui_discovery(self, probe):
        for mode in ("gui", "headless"):
            code, packet = invoke("capabilities", "--mode", mode)
            self.assertEqual(code, 0)
            ops = {item["operation"]: item for item in packet["result"]["operations"]}
            self.assertEqual(ops["collab.open"]["available"], mode == "gui")
            self.assertTrue(ops["collab.status"]["available"])
            self.assertTrue(ops["collab.open"]["requires_gui"])

    def test_discoverable_examples(self):
        for op in COMMANDS:
            with self.subTest(op=op):
                sample = example(op)
                validate(sample["request"])
                if op.startswith(("collab.", "asset.", "resource.")) or op in ("workspace.import", "workspace.export"):
                    flags = shlex.split(sample["cli"])[1:-1]
                    req = parse_flags(flags, "example")
                    validate(req)
                    self.assertEqual(req, sample["request"])

    @patch("b3d.core.dispatch", return_value={})
    def test_batch_transports(self, dispatch):
        req = example("batch.run")["request"]
        req["parameters"]["steps"] = req["parameters"]["steps"] + [
            {"id": "b", "operation": "view.capture", "after": ["a"],
             "targets": ["city_main"], "parameters": {"angle": "top"}}
        ]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "批次 檔案.json"
            path.write_text(json.dumps(req["parameters"]), encoding="utf-8-sig")
            for args in [["batch", "run", "--file", str(path), "--async", "--atomic"],
                         ["batch", "run", "--steps", json.dumps(req["parameters"]["steps"]), "--async", "--atomic"],
                         ["execute", "--stdin"]]:
                code, result = invoke(*args, stdin=json.dumps(req))
                self.assertEqual(code, 0, result)
                actual = dispatch.call_args.args[0]
                self.assertEqual(actual, dict(req, request_id=actual["request_id"]))

    @patch("b3d.core.dispatch", return_value={})
    def test_multi_target_build_and_page(self, dispatch):
        for args in [["--target", "A", "--target", "B", "--plan-id", "a", "--plan-id", "b"],
                     ["A", "B", "--plan-ids", '["a","b"]']]:
            code, result = invoke("world", "build", *args, "--async")
            self.assertEqual(code, 0, result)
            req = dispatch.call_args.args[0]
            self.assertEqual(req["targets"], ["A", "B"])
            self.assertEqual(req["parameters"], {"plan_ids": ["a", "b"]})
        for args in ["inspect A B", "task get job", "task list", "world list"]:
            self.assertEqual(invoke(*args.split(), "--limit", "4", "--cursor", "next")[0], 0)
            self.assertEqual(dispatch.call_args.args[0]["options"], {"limit": 4, "cursor": "next"})

    @patch("b3d.core.dispatch")
    def test_invalid_inputs_before_dispatch(self, dispatch):
        for text in ["collab edit --scene main --actor a --object camera --field ortho_scale --value 1",
                     "collab edit main --actor a --object camera --field scale --value true --base-revision r",
                     "collab edit main --actor a --object a --field facade --value invalid --base-revision r",
                     "collab resolve main --actor a --conflict-id conflict --choice bad",
                     "asset create paint --color bad", "asset link paint --object-id x --mode follow",
                     "world build A B --plan-id one", "world build A --plan-id one --plan-id two",
                     "world build A A --plan-id one --plan-id two", "batch run --steps []",
                     "resource configure --slots 0", "resource configure --slots false",
                     "task list --limit -1", "inspect A --target B", "execute --stdin --target A"]:
            with self.subTest(args=text):
                self.assertEqual(invoke(*text.split())[0], 2)
        dispatch.assert_not_called()

    def test_real_resource_and_asset(self):
        with TemporaryDirectory() as path:
            def call(*args):
                code, packet = invoke(*args, "--workspace", path)
                self.assertEqual(code, 0, packet)
                return packet["result"]

            call("workspace", "init", "m2")
            call("resource", "configure", "--slots", "1")
            self.assertEqual(call("resource", "inspect", "host_local")["policy"]["slots"], 1)
            created = call("asset", "create", "paint", "--color", "#BB3399")
            self.assertEqual(call("asset", "inspect", "paint")["version"], created["version"])
