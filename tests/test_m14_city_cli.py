"""沿岸城市的可探索 CLI、跨批次順序和單多工作者結果。"""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import game, store
from b3d.discovery import example
from tests.test_cli import invoke


HOST = Path(os.environ.get("B3D_M14_CITY_EXE", ".runtime/m14/city_native/b3d-game.exe")).resolve()


@unittest.skipUnless(HOST.is_file(), "請先建置 npc,physics,assets,play")
class CityCli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "城市"
        store.init(self.root, "城市")

    def simulate(self, targets, ticks, workers):
        with patch.dict(game._HOSTS, {"game": HOST}):
            code, result = invoke("game", "crowd", "simulate", *targets, "--ticks", str(ticks),
                                  "--workers", str(workers), "--seed", "42", "--workspace", str(self.root))
        self.assertEqual(code, 0, result)
        return result["result"]["items"]

    def test_replay(self):
        self.assertIn("game crowd simulate", example("game.crowd.simulate")["cli"])
        reference = self.simulate(["west"], 13, 1)[0]
        west, east = self.simulate(["west", "east"], 13, 6)
        self.assertEqual(reference, {**west, "workers": 1})
        self.assertEqual([west["target"], east["target"]], ["west", "east"])
        for city in [west, east]:
            self.assertEqual(city["population"], [100, 900, 9000])
            self.assertEqual(city["updated"], [500, 1800, 9000])
            self.assertEqual(city["routes"], [500, 1800, 0])
            self.assertEqual(city["moves"], 13000)
            self.assertEqual(city["quest"], "accepted")
            self.assertGreater(city["near_position_m"][0], -100)
            self.assertGreater(city["mid_position_m"][0], -100)

    def test_page_boundary(self):
        targets = [f"coast-{i}" for i in range(17)]
        cities = self.simulate(targets, 2, 6)
        self.assertEqual([city["target"] for city in cities], targets)
        self.assertEqual([city["seed"] for city in cities], list(range(42, 59)))
        self.assertTrue(all(city["moves"] == 2000 for city in cities))


if __name__ == "__main__":
    unittest.main()
