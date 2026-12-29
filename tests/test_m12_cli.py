"""檢查 M12 入口與參數。原生執行另見 scripts/m12_world.py。"""
import shlex
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from b3d import game, store
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from b3d.game_commands_m12 import COMMANDS
from tests.test_cli import invoke

HOST = Path(__file__).resolve().parents[1] / ".runtime/m12/check/b3d-game.exe"


class WorldCLI(unittest.TestCase):
    @unittest.skipUnless(HOST.is_file(), "需先按 M12_START 建置獨立原生宿主")
    def test_native_batch_and_target_binding(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(game._HOSTS, game=HOST):
            root = Path(folder) / "分區"
            store.init(root, "分區")

            def call(*args, targets=("alpha", "beta")):
                options = [v for key in targets for v in ("--target", key)]
                return invoke("game", "world", *args, *options, "--workspace", str(root), "--branch", "海港")

            code, response = call("plan", "--cells", '["0,0","1,0"]')
            self.assertEqual(code, 0, response)
            plan = response["result"]["plan_id"]
            self.assertEqual(call("build", "--plan-id", plan, targets=("alpha",))[0], 2)
            code, response = call("build", "--plan-id", plan)
            self.assertEqual(code, 0, response)
            self.assertTrue(response["result"]["task_id"])
            code, response = call("inspect", "--summary")
            self.assertEqual(code, 0, response)
            self.assertEqual([row["world_id"] for row in response["result"]["items"]], ["alpha", "beta"])

    def test_examples(self):
        for operation in COMMANDS:
            with self.subTest(operation=operation):
                sample = example(operation)
                request = parse_flags(shlex.split(sample["cli"])[1:-1], "example")
                validate(request)
                self.assertEqual(request, sample["request"])

    @patch("b3d.game.dispatch")
    def test_validation(self, dispatch):
        for args in [
            ["build"],
            ["plan", "--workers", "0"],
            ["plan", "--cells", '["1,0","1,0"]'],
            ["inspect", "--page-size", "257"],
            ["stream", "--tick", "-1"],
            ["sample", "--tick", "1"],
            ["merge", "--mode", "invalid", "--source-branch", "x", "--ancestor-revision", "a"],
            ["inspect", "--unexpected", "1"],
        ]:
            with self.subTest(args=args):
                self.assertEqual(invoke("game", "world", *args, "--target", "island.relight")[0], 2)
        dispatch.assert_not_called()
