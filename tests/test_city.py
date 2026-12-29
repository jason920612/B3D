import copy
import json
import unittest
from pathlib import Path

from b3d import B3DError
from b3d.city import evaluate


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "city"


class CityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = json.loads((EXAMPLE / "world.json").read_text("utf-8"))
        cls.previous = json.loads(json.dumps(evaluate(cls.source)))

    def setUp(self):
        self.world = copy.deepcopy(self.source)

    def build(self, **values):
        for key, value in values.items():
            self.world["parameters"][key]["value"] = value
        return evaluate(self.world, self.previous)

    def test_bindings(self):
        city = self.previous
        self.assertEqual(city["lock"], json.loads((EXAMPLE / "lock.json").read_text("utf-8")))
        self.assertEqual(city["summary"], dict(buildings=10, streets=10, residents=1000,
                                               motion=1000, lighting=1))
        self.assertEqual(city["buildings"][0]["facade"], "blue")
        self.assertEqual(city["buildings"][0]["id"], "city/west/homes/lot-01")
        self.assertEqual(city["plots"][0]["center"], [100, 250])
        for key, count in city["summary"].items():
            self.assertEqual(len({obj["id"] for obj in city[key]}), count)
        for resident, motion in zip(city["residents"], city["motion"], strict=True):
            self.assertEqual(resident["id"], motion["resident_id"])
            self.assertEqual(city["streets"][resident["index"]]["id"], motion["street_id"])
            self.assertTrue(0 <= motion["phase"] < 1)

    def test_expansion(self):
        result = self.build(population=1200)
        self.assertEqual(result["affected"], ["east"])
        self.assertEqual(result["changes"]["added"], ["city/east/homes/lot-01", "city/east/homes/lot-02"])
        self.assertEqual(result["cache"]["unchanged"], ["west/lots"])
        for node in ("roads", "homes", "people", "traffic"):
            self.assertIn("west/" + node, result["cache"]["reused"])
        for port in ("motion", "buildings", "streets", "residents"):
            old = self.previous[port]
            self.assertEqual(result[port][:len(old)], old)
            self.assertEqual(len(result[port]), 1200 if port in ("motion", "residents") else 12)
        result["buildings"][0]["facade"] = "brick"
        self.assertEqual(self.previous["buildings"][0]["facade"], "blue")

    def test_port_reuse(self):
        result = self.build(population=999)
        self.assertEqual(result["summary"]["motion"], 999)
        self.assertEqual(result["summary"]["residents"], 999)
        self.assertIn("west/roads", result["cache"]["reused"])
        self.assertIn("west/homes", result["cache"]["reused"])

    def test_light_only(self):
        result = self.build(sun_angle=50)
        self.assertEqual(result["cache"]["evaluated"], ["_world/sun"])
        self.assertEqual(result["sun_angle"], 50)
        self.assertEqual(result["motion"], self.previous["motion"])

    def test_order_independence(self):
        self.world["nodes"].reverse()
        self.world["space"]["tiles"].reverse()
        self.assertEqual(evaluate(self.world), self.previous)
        self.assertEqual(self.build()["cache"]["evaluated"], [])

    def test_missing_target_and_explicit_resolution(self):
        result = self.build(population=0)
        self.assertEqual(result["conflicts"][0]["target"], self.world["overrides"][0]["target"])
        self.assertEqual(len(self.previous["buildings"]), 10)
        self.world["overrides"].clear()
        empty = self.build()
        self.assertEqual(empty["conflicts"], [])
        self.assertEqual(empty["buildings"], [])

    def test_reject_out_of_range_and_wrong_types(self):
        for invalid in [2001, -1, 3.5, True, "100"]:
            with self.subTest(population=invalid), self.assertRaises(B3DError) as cm:
                self.build(population=invalid)
            self.assertEqual(cm.exception.details["path"], "parameters.population.value")

    def test_locked_dependencies_reported_together(self):
        self.world["nodes"][0]["op"] = "city.lots@3"
        self.world["assets"].pop("blue")
        with self.assertRaises(B3DError) as cm:
            self.build()
        self.assertEqual(set(cm.exception.details["missing"]), {"nodes.lots.op", "assets.blue"})

    def test_reject_invalid_graph(self):
        self.world["nodes"][1]["inputs"]["lots"]["from"] = "traffic.tracks"
        with self.assertRaises(B3DError) as cm:
            self.build()
        self.assertEqual(cm.exception.details["path"], "nodes.roads.inputs.lots")
