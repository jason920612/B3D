import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import B3DError
from b3d.cli import main
from b3d.discovery import COMMANDS, example


def invoke(*args, stdin=""):
    with patch("sys.stdout", io.StringIO()) as output, patch("sys.stdin", io.StringIO(stdin)):
        code = main([*args, "--json"])
    return code, json.loads(output.getvalue())


class CliTests(unittest.TestCase):
    def test_independent_processes(self):
        def call(*args, stdin=None):
            result = subprocess.run(
                [sys.executable, "-m", "b3d", *args, "--json"],
                cwd=Path(__file__).resolve().parents[1], capture_output=True,
                input=stdin, text=True, encoding="utf-8", timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return json.loads(result.stdout)["result"]

        with TemporaryDirectory() as folder:
            workspace = Path(folder) / "雙區 城市"
            created = call("workspace", "init", "範例", "--workspace", str(workspace))
            snapshot = call("--workspace", str(workspace), "world", "list")
            self.assertEqual(created["revision"], snapshot["revision"])
            req = example("world.list")["request"]
            req["workspace"] = str(workspace)
            data = json.dumps(req, ensure_ascii=False)
            path = Path(folder) / "request.json"
            path.write_text(data, encoding="utf-8")
            self.assertEqual(snapshot, call("execute", "--file", str(path)))
            self.assertEqual(snapshot, call("execute", "--stdin", stdin=data))

    @patch("b3d.core.dispatch", return_value={"task_id": "t"})
    def test_equivalent_build_and_plan(self, dispatch):
        for op in ["world.plan", "world.build", "task.get", "inspect", "view.capture"]:
            ex = example(op)
            code, _ = invoke(*ex["cli"].split()[1:-1])
            self.assertEqual(code, 0)
            flags = dispatch.call_args.args[0]
            request = ex["request"]
            request["request_id"] = flags["request_id"]
            code, _ = invoke("execute", "--stdin", stdin=json.dumps(request))
            self.assertEqual(code, 0)
            self.assertEqual(dispatch.call_args.args[0], flags)

    @patch("b3d.engine.probe", return_value={"available": False})
    def test_discovery(self, probe):
        self.assertEqual(invoke()[0], 0)
        probe.assert_not_called()
        code, response = invoke("capabilities")
        self.assertEqual(code, 0)
        ops = {op["operation"]: op["available"] for op in response["result"]["operations"]}
        self.assertEqual(ops.keys(), COMMANDS.keys())
        self.assertFalse(ops["world.build"])
        self.assertTrue(ops["world.plan"])
        self.assertIn("options", invoke("schema", "world", "build")[1]["result"])
        self.assertTrue(invoke("search", "城市")[1]["result"]["operations"])
        self.assertEqual(invoke("help", "world")[0], 0)

    @patch("b3d.core.dispatch")
    def test_invalid_input(self, dispatch):
        for raw in ["[]", "null", '{"x":1,"x":2}', '{"x":1e999}', '{"x":NaN}']:
            self.assertEqual(invoke("execute", "--stdin", stdin=raw)[0], 2)
        for args in ["world plan city --set population=true", "world build city",
                     "world plan city --set sun_angle=42 --set sun_angle=37",
                     "task get x --async", "execute --stdin --workspace x",
                     "view capture --scene a --scene b", "inspect --unknown", "wrold plan"]:
            code, response = invoke(*args.split())
            self.assertEqual(code, 2, args)
            self.assertEqual(response["error"]["code"], "INVALID_ARGUMENT")
        req = example("task.get")["request"]
        for change, expected in [({"protocol": "2.0"}, "UNSUPPORTED_PROTOCOL"),
                                 ({"parameters": {"task_id": 1}}, "INVALID_ARGUMENT"),
                                 ({"unexpected": True}, "INVALID_ARGUMENT")]:
            data = json.dumps({**req, **change})
            code, response = invoke("execute", "--stdin", stdin=data)
            self.assertEqual(code, 2)
            self.assertEqual(response["request_id"], req["request_id"])
            self.assertEqual(response["error"]["code"], expected)
        dispatch.assert_not_called()

    def test_stream_recovery(self):
        req = example("help")["request"]
        lines = "\n".join([json.dumps(req), "{broken", json.dumps({**req, "request_id": "b"})])
        with patch("sys.stdout", io.StringIO()) as output, patch("sys.stdin", io.StringIO(lines)):
            self.assertEqual(main(["execute", "--stream"]), 8)
        a, bad, b = map(json.loads, output.getvalue().splitlines())
        self.assertTrue(a["success"] and b["success"])
        self.assertEqual(b["request_id"], "b")
        self.assertEqual(bad["error"]["details"]["line"], 2)

    def test_execution_errors(self):
        for code, expected in [("NOT_FOUND", 3), ("PERMISSION_DENIED", 4), ("REVISION_CONFLICT", 5),
                               ("WORKER_LOST", 6), ("CANCELLED", 7), ("PARTIAL", 8)]:
            with patch("b3d.core.dispatch", side_effect=B3DError(code, "操作失敗")):
                self.assertEqual(invoke("task", "get", "task_01")[0], expected)
