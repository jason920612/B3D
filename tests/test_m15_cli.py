"""M15 命令契約與可選的原生多人整合驗證。"""
import os
import json
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

from b3d.cli import parse_flags, validate
from b3d.discovery import example
from b3d.game_commands_m15 import COMMANDS
from tests.test_cli import invoke


class NetworkCommands(unittest.TestCase):
    def test_examples(self):
        for name in COMMANDS:
            with self.subTest(operation=name):
                shown = example(name)
                req = parse_flags(shlex.split(shown["cli"])[1:-1], "example")
                validate(req)
                self.assertEqual(req, shown["request"])

    @patch("b3d.game.dispatch")
    def test_reject_before_submit(self, dispatch):
        for args in [
            ("join", "--role", "moderator"),
            ("join", "--role", "player", "--position", "[0,0,0]"),
            ("start", "--capacity", "65"),
            ("step", "--ticks", "3601"),
            ("transfer", "--player-id", "p1"),
            ("leave",),
        ]:
            self.assertEqual(invoke("game", "net", args[0], "island", *args[1:])[0], 2)
        dispatch.assert_not_called()

    @unittest.skipUnless(os.getenv("B3D_TEST_SERVER"), "設定 B3D_TEST_SERVER 後驗證獨立程序")
    def test_dedicated(self):
        from scripts.check_m15 import run
        run(Path(os.environ["B3D_TEST_SERVER"]).resolve(), None, ["A03", "A04"])

    @unittest.skipUnless(os.getenv("B3D_TEST_SERVER"), "設定 B3D_TEST_SERVER 後驗證獨立程序")
    def test_receipts_and_live_baselines(self):
        from scripts.check_m15 import Server
        with tempfile.TemporaryDirectory(prefix="b3d-m15-cache-") as tmp:
            server = Server(Path(os.environ["B3D_TEST_SERVER"]).resolve(), Path(tmp))
            call = server.call
            try:
                call("start", seed=7)
                me = call("join", role="player", player_id="alice", caller="alice")
                peer = dict(caller="alice", connection_id=me["connection_id"])
                baseline = call("inspect", **peer, resync=True)["packet"]["baseline_id"]
                # Apply in target-tick order even though the later sequence arrived first.
                for seq in [2, 1]:
                    receipt = call("game.input.submit", **peer, player_id="alice",
                                   input_seq=seq, target_tick=seq, actions=[])
                    self.assertEqual(receipt["status"], "queued")
                call("step", ticks=1)
                checkpoint = Path(tmp, "network", "checkpoint.json")
                state = json.loads(checkpoint.read_bytes())["state"]["worlds"]["island"]
                self.assertIsNone(state["peers"][me["connection_id"]]["replica"])
                records = state["accounts"]["alice"]["records"]
                self.assertEqual([records[k]["status"] for k in ("1", "2")], ["applied", "queued"])
                self.assertEqual(call("inspect", **peer, ack_baseline=baseline)["closed_seq"], 1)
                call("step", ticks=1)
                self.assertEqual(call("inspect", **peer)["closed_seq"], 2)
                call("stop")
            finally:
                if server.pid:
                    server.interrupt()
