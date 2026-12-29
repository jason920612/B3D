from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from b3d import B3DError, city, store, tool_registry, world_tool

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class WorldToolTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store.init(self.root, "world-tools")
        self.world = json.loads((EXAMPLES / "world-tools/world.json").read_text(encoding="utf-8"))
        self.road = json.loads((EXAMPLES / "tools/road/manifest.json").read_text(encoding="utf-8"))
        tool_registry.register(self.root, self.road)

    def test_initial_activation_and_rebuild_after_upgrade(self):
        with self.assertRaises(B3DError):
            world_tool.evaluate(self.root, self.world)
        tool_registry.install(self.root, self.road["id"])
        prev = world_tool.evaluate(self.root, self.world)
        prior = prev["world_tools"][0]
        self.assertAlmostEqual(prior["mesh"]["area"], 300)
        upgraded = {**self.road, "version": "1.3.0"}
        tool_registry.register(self.root, upgraded)
        tool_registry.install(self.root, upgraded["id"] + "@1.3.0")
        self.world["parameters"]["width_m"]["value"] = 6
        current = world_tool.evaluate(self.root, self.world, prev)
        node = current["world_tools"][0]
        self.assertEqual(current["changes"]["modified"], [prior["id"]])
        self.assertEqual(node["lock"], prior["lock"])
        self.assertAlmostEqual(node["mesh"]["area"], 600)
        self.assertEqual(current["cache"]["evaluated"], ["tools/cycleway"])
        self.assertEqual(current["buildings"], prev["buildings"])
        with closing(store.connect(self.root)) as db:
            world_tool.verify(db, current)
            current["world_tools"][0]["mesh"]["area"] = 0
            with self.assertRaises(B3DError):
                world_tool.verify(db, current)

    def test_removal_preserves_city(self):
        tool_registry.install(self.root, self.road["id"])
        prev = world_tool.evaluate(self.root, self.world)
        self.world["parameters"]["sun_angle"]["value"] = 50
        lit = world_tool.evaluate(self.root, self.world, prev)
        self.assertIn("tools/cycleway", lit["cache"]["reused"])
        del self.world["world_tools"], self.world["parameters"]["width_m"]
        cleaned = world_tool.evaluate(self.root, self.world, lit)
        self.assertEqual(cleaned["changes"]["removed"], ["boulevard/tools/cycleway"])
        self.assertEqual(cleaned["summary"], city.evaluate(self.world)["summary"])
        self.assertNotIn("world_tools", cleaned)

    def test_bad_binding_and_denied_permissions(self):
        tool_registry.install(self.root, self.road["id"])
        bad = deepcopy(self.world)
        bad["world_tools"][0]["inputs"]["width_m"] = {"param": "bad"}
        with self.assertRaises(B3DError):
            world_tool.evaluate(self.root, bad)
        manifest = {**self.road, "permissions": [*self.road["permissions"], "network"], "version": "2.0.0"}
        tool_registry.register(self.root, manifest)
        self.world["world_tools"][0]["op"] = manifest["id"] + "@2.0.0"
        with self.assertRaises(B3DError) as e:
            world_tool.evaluate(self.root, self.world)
        self.assertEqual(e.exception.code, "PERMISSION_DENIED")
