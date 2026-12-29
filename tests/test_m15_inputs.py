"""M15-A06 兩端輸入證據及可選原生測試。"""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest

from scripts.bench_m15 import run
from scripts.m15_endpoint import expected_inputs, inputs_accounted


class BenchmarkInputs(unittest.TestCase):
    def test_batches(self):
        self.assertEqual(expected_inputs(60)["up_bytes"], 62)
        self.assertEqual(expected_inputs(63)["up_bytes"], 68)
        full = expected_inputs(27000)
        self.assertEqual(full["batches"], 899)
        self.assertEqual(full["rounds"], [
            dict(first_seq=i * 9000 + 1, last_seq=(i + 1) * 9000, warmup=1800, measured=7200)
            for i in range(3)
        ])

    def test_reconcile(self):
        ticks = 27000
        players = [dict(instance_id=world, player_id=f"p{i}", inputs=expected_inputs(ticks))
                   for world in ("island-a", "island-b") for i in range(8)]
        clients = dict(clients=players, authority_epoch="epoch", ticks=ticks,
                       inputs_submitted=16 * ticks, up_bytes=16 * expected_inputs(ticks)["up_bytes"])
        load = dict(inputs=[dict(row, consumed=ticks) for row in reversed(deepcopy(players))],
                    complete=True, error="", cycle=ticks, target_ticks=ticks, authority_epoch="epoch")
        self.assertTrue(inputs_accounted(load, clients, ticks))
        self.assertFalse(inputs_accounted(load, dict(clients, authority_epoch="other"), ticks))
        self.assertFalse(inputs_accounted(load, dict(clients, clients=players[:8] * 2), ticks))
        load["inputs"][0]["consumed"] -= 1
        self.assertFalse(inputs_accounted(load, clients, ticks))
        load["inputs"][0]["consumed"] += 1
        players[0]["inputs"]["rounds"][0]["measured"] -= 1
        players[0]["inputs"]["rounds"][1]["measured"] += 1
        self.assertFalse(inputs_accounted(load, clients, ticks))

    @unittest.skipUnless(os.getenv("B3D_TEST_SERVER"), "設定 B3D_TEST_SERVER 驗證原生連線")
    def test_native_refill(self):
        exe = Path(os.environ["B3D_TEST_SERVER"]).resolve()
        with tempfile.TemporaryDirectory() as root:
            result = run(exe, Path(root), 123, 60, exe.with_name("b3d-client" + exe.suffix), False)
        self.assertTrue(result["clients"]["passed"] and result["clients"]["accounted"])
        self.assertEqual(result["clients"]["inputs_submitted"], 16 * 123)
