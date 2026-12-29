"""M14 的 CLI 範例、送出前驗證及跨分支隔離。"""
import os
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

from b3d import game, game_commands_m14, store
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from tests.test_cli import invoke


HOST = Path(os.environ.get("B3D_M14_EXE", ".runtime/game/build/b3d-game.exe")).resolve()


class NpcCli(unittest.TestCase):
    def test_examples(self):
        for operation in game_commands_m14.COMMANDS:
            with self.subTest(operation=operation):
                shown = example(operation)
                request = parse_flags(shlex.split(shown["cli"])[1:-1], "example")
                validate(request)
                self.assertEqual(shown["request"], request)

    def test_unknown_field(self):
        with patch("b3d.game.dispatch") as dispatch:
            code, out = invoke("game", "npc", "inspect", "city", "--entity-ids", '["g"]',
                               "--tick", "0", "--channels", '["goal"]', "--unknown", "1")
            self.assertNotEqual(code, 0)
            self.assertEqual(out["error"]["code"], "INVALID_ARGUMENT")
            dispatch.assert_not_called()

    @unittest.skipUnless(HOST.is_file(), "請先建置 npc,physics")
    def test_cli(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder, patch.dict(
                game._HOSTS, {"game": HOST}):
            root = Path(folder) / "城市"
            store.init(root, "城市")
            def run(op, *args, branch="main"):
                return invoke("game", "npc", op, "west", *args, "--workspace", str(root),
                              "--branch", branch)
            code, out = run("control", "--entity-ids", '["g"]', "--tick", "0", "--action", "start")
            self.assertEqual(code, 0, out)
            code, out = run("step", "--tick", "1", "--targets", '[{"entity_id":"p","position_m":[4,0,0]}]')
            self.assertEqual(code, 0, out)
            self.assertIn("task_id", out["result"])
            query = ["--entity-ids", '["g"]', "--tick", "1", "--channels", '["sample"]']
            code, out = run("inspect", *query)
            self.assertEqual(code, 0, out)
            self.assertEqual("visible", out["result"]["items"][0]["actors"][0]["sample"]["status"])
            _, out = run("inspect", *query, branch="draft")
            self.assertEqual("NOT_FOUND", out["error"]["code"])
