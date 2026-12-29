"""遊戲工作空間、傳輸與原生介面驗收。"""
from pathlib import Path
import json
import shlex
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from b3d import game, game_commands, store
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from tests.test_cli import invoke


class GameCliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "海岸 圖"
        self.workspace = store.init(self.root, "海岸")

    def call(self, *args, branch="main"):
        return invoke(*args, "--workspace", str(self.root), "--branch", branch)

    def success(self, *args, **kwargs):
        code, packet = self.call(*args, **kwargs)
        self.assertEqual(code, 0, packet)
        return packet["result"]

    def test_examples_and_partial_help(self):
        self.assertEqual(len(game_commands.COMMANDS), 10)
        for name in game_commands.COMMANDS:
            with self.subTest(operation=name):
                spec = example(name)
                req = parse_flags(shlex.split(spec["cli"])[1:-1], "example")
                validate(req)
                self.assertEqual(req, spec["request"])
        self.assertLessEqual(set(game_commands.COMMANDS),
                             {row["operation"] for row in self.success("game")["operations"]})
        self.assertEqual(len(self.success("game", "runtime")["operations"]), 4)
        self.assertEqual(self.success("game", "module", "plan", "--help")["target"]["count"], "1+")

    def test_missing_runtime_and_schema(self):
        with patch.object(game, "BINARY", self.root / "missing.exe"):
            result = self.success("schema", "game", "runtime", "step")
            self.assertFalse(result["runtime"]["available"])
            self.assertIn("expected_tick", result["parameters"]["required"])
            operations = [row for row in self.success("search", "game.")["operations"]
                          if row["operation"] in game_commands.COMMANDS]
            self.assertEqual(len(operations), 10)
            self.assertTrue(all(not row["available"] and row["reason"] for row in operations))
            self.assertEqual(self.call("game", "runtime", "create", "x", "--fixture", "counter")[0], 3)

    @patch("b3d.core.dispatch", return_value={"items": []})
    def test_realtime_flag_and_budget_contract(self, dispatch):
        operation = ["game", "runtime", "step", "run-a", "--expected-tick", "0", "--ticks", "6"]
        properties = self.success("help", "game", "runtime", "step")["parameters"]["properties"]
        self.assertIs(properties["realtime"]["default"], False)
        self.assertEqual(properties["catchup_budget"]["default"], 4)
        for flags, expected in [
            ([], {}),
            (["--realtime", "false"], {"realtime": False}),
            (["--realtime"], {"realtime": True}),
            (["--realtime", "--catchup-budget", "2"], {"realtime": True, "catchup_budget": 2}),
        ]:
            self.success(*operation, *flags)
            self.assertEqual(dispatch.call_args.args[0]["parameters"],
                             {"ticks": 6, "expected_tick": 0, **expected})
        dispatch.reset_mock()
        for flags in (["--catchup-budget", "2"], ["--realtime", "false", "--catchup-budget", "2"],
                      ["--realtime", "--catchup-budget", "0"], ["--realtime", "1"]):
            self.assertEqual(self.call(*operation, *flags)[0], 2)
        dispatch.assert_not_called()

    @patch("b3d.game.execute")
    def test_reject_malformed_before_dispatch(self, execute):
        for suffix in (
            ["create", "a", "--fixture", "counter", "--seed", "true"],
            ["create", "a", "--fixture", "counter", "--seed", str(2**64)],
            ["create", "a", "--fixture", "counter", "--step", '{"numerator":1,"denominator":0}'],
            ["create", "a", "--fixture", "counter", "--scheduler", '{"slots":0}'],
            ["step", "a", "--ticks", "1"],
            ["step", "a", "a", "--ticks", "1", "--expected-tick", "0"],
            ["step", "a", "--ticks", "1", "--expected-tick", "0", "--inputs", '[{"add":5}]'],
            ["inspect", "a", "--actor", "admin"],
            ["inspect", "a", "--atomic"],
        ):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.call("game", "runtime", *suffix)[0], 2)
        execute.assert_not_called()

    def test_wire_equivalence_and_branch_scope(self):
        flags = ["game", "runtime", "step", "--target", "a", "--target", "b", "--ticks", "1",
                 "--expected-tick", "0", "--idempotency-key", "retry", "--workspace", str(self.root),
                 "--branch", "draft/甲", "--inputs", '[{"source":"ai","sequence":2,"tick":1,"add":7}]']
        req = parse_flags(flags, "q")
        sent = []

        def invoke_host(args, payload):
            wire = json.loads(payload)
            sent.append((args, wire))
            return 0, {"protocol": "1.0", "request_id": wire["request_id"], "success": True,
                       "result": {"items": [], "metrics": {}}}

        with patch.object(game, "_invoke", side_effect=invoke_host):
            self.assertEqual(invoke(*flags)[0], 0)
            self.assertEqual(invoke("execute", "--stdin", stdin=json.dumps(req))[0], 0)
        a, b = sent
        self.assertEqual(a[0], b[0])
        self.assertEqual(a[1], {**b[1], "request_id": a[1]["request_id"]})
        self.assertEqual(b[1]["workspace"], self.workspace["workspace_id"])
        self.assertEqual(b[1]["branch"], "draft/甲")
        self.assertEqual(b[1]["options"], {"idempotency_key": "retry"})
        self.assertEqual(b[1]["parameters"]["inputs"][0]["add"], 7)
        self.assertTrue(Path(a[0][1]).is_relative_to(self.root.resolve()))
        self.assertNotEqual(game.data_root(self.root, "main"), game.data_root(self.root, "draft/甲"))
        self.assertEqual(self.call("world", "list", branch="draft/甲")[0], 3)

    def test_native_failure_propagation(self):
        req = example("game.runtime.inspect")["request"]
        req["workspace"] = str(self.root)
        error = {"code": "PARTIAL", "message": "partial", "retryable": False,
                 "details": {"items": [{"target": "a", "tick": 3}, {"target": "b", "error": {}}]}}
        packet = {"protocol": "1.0", "request_id": "example", "success": False, "error": error}
        with patch.object(game, "_invoke", return_value=(8, packet)):
            self.assertEqual(invoke("execute", "--stdin", stdin=json.dumps(req)), (8, packet))
            packet["request_id"] = "wrong"
            self.assertEqual(invoke("execute", "--stdin", stdin=json.dumps(req))[0], 7)
        with patch.object(game, "BINARY", Path(__file__)), patch.object(
                subprocess, "run", return_value=subprocess.CompletedProcess([], 1, b"")):
            self.assertEqual(invoke("execute", "--stdin", stdin=json.dumps(req))[0], 6)

    @unittest.skipUnless(game.BINARY.is_file(), "請先建置 M6 原生宿主")
    def test_async_partial_branch_and_retry(self):
        branch = "開發/港口"

        def finish(task):
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                result = self.success("task", "get", task, branch=branch)
                if result["status"] not in ("queued", "running"):
                    return result
                time.sleep(0.1)
            self.fail("背景工作未在期限內完成")

        task = self.success("game", "runtime", "create", "A", "B", "--fixture", "counter", "--async",
                            "--scheduler", '{"cancel":["B"]}', branch=branch)["task_id"]
        self.assertEqual(self.call("task", "get", task)[0], 3)
        first = finish(task)
        self.assertEqual(first["status"], "partial", first)
        self.assertEqual(first["items"][1]["error"]["code"], "CANCELLED")
        retry = self.success("task", "retry", task, branch=branch)
        self.assertEqual([row["target"] for row in finish(retry["task_id"])["items"]], ["B"])

    @unittest.skipUnless(game.BINARY.is_file(), "請先建置 M6 原生宿主")
    def test_native_multiverse_snapshot_replay(self):
        def run(*args):
            return self.success("game", *args, branch="海岸/測試")["items"]

        self.assertTrue(self.success("schema", "game", "runtime", "inspect")["runtime"]["registry"])
        one, two = run("runtime", "create", "island", "city", "--fixture", "counter")
        a, b = one["instance_id"], two["instance_id"]
        self.assertNotEqual(a, b)
        self.assertEqual(self.call("game", "runtime", "inspect", a)[0], 3)
        step = ["runtime", "step", a, "--expected-tick", "0", "--ticks", "2", "--idempotency-key", "stepA"]
        self.assertEqual(run(*step)[0]["tick"], 2)
        self.assertEqual(run(*step)[0]["tick"], 2)
        self.assertEqual([i["counter"] for i in run("runtime", "inspect", a, b)], [2, 0])
        snapshot = run("snapshot", "save", a)[0]["snapshot_id"]
        run("runtime", "step", a, "--expected-tick", "2", "--ticks", "2",
            "--inputs", '[{"source":"ai","sequence":1,"tick":3,"add":7}]')
        fork = run("snapshot", "restore", snapshot)[0]["instance_id"]
        self.assertEqual(run("runtime", "inspect", fork)[0]["counter"], 2)
        self.assertTrue(run("replay", "verify", snapshot, "--instance-id", a, "--end-tick", "4")[0]["passed"])
        run("module", "inspect", b)
        plan = run("module", "plan", b, "--candidate", "counter.v2")[0]["plan_id"]
        run("module", "apply", b, "--plan-id", plan)
        timed = run("runtime", "step", b, "--expected-tick", "0", "--ticks", "2",
                    "--realtime", "--catchup-budget", "1")[0]
        self.assertEqual(timed["realtime"]["catchup_budget"], 1)
        self.assertEqual(timed["realtime"]["committed_ticks"], timed["tick"])
        self.assertLessEqual(timed["tick"], 2)
        run("runtime", "stop", a, b, fork)
