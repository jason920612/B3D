"""只檢查介面差異及協議。真實 Blender 視窗另由 scripts/check_m8_gui.py 驗收。"""
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from b3d import m8_gui, m8_store
from b3d.cli import validate


class GuiProtocolTests(unittest.TestCase):
    def test_picking_requires_same_instance_source_revision_and_intact_plane(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            sources = [{"asset_id": "tower", "revision": "r1"}, {"asset_id": "harbor", "revision": "r2"}]
            blob = m8_store.encode({"sources": sources})
            digest = m8_store.digest(blob)
            m8_store.write(root / "assets" / "manifests" / digest, blob)
            plane = bytes(4) + (7).to_bytes(4, "little")
            path = root / "id.bin"
            path.write_bytes(plane)
            manifest = dict(instance_id="a", width=2, height=1, module_lock={"manifest_digest": digest},
                            mapping=[dict(entity_id="tower::lamp", instance_id="a", id=7)],
                            planes={"instance_id": dict(path=path.name, digest=m8_store.digest(plane))})
            self.assertEqual(m8_gui.pick(root, manifest, "a", "tower", "r1", 1, 0), "lamp")
            for args in (("b", "r1", 1), ("a", "r2", 1), ("a", "r1", 0)):
                with self.assertRaises(ValueError):
                    m8_gui.pick(root, manifest, args[0], "tower", args[1], args[2], 0)
            path.write_bytes(bytes(8))
            with self.assertRaisesRegex(ValueError, "摘要"):
                m8_gui.pick(root, manifest, "a", "tower", "r1", 1, 0)

    def test_transform_is_sent_once_and_preserves_other_entities(self):
        original = {"lamp": {"position": [1, 0, 0], "matrix": [1., 2., 3.]},
                    "wall": {"base_color": [.1, .25, .75, 1.]}}
        local = {"lamp": {"position": [2, 0, 0], "matrix": [2., 2., 3.]},
                 "wall": {"base_color": [.100000001, .25, .75, 1.]}}
        self.assertEqual(m8_gui.delta(original, local), [
            {"entity_id": "lamp", "field": "matrix", "value": [2., 2., 3.]}])
        self.assertEqual(m8_gui.delta(local, local), [])
        del local["wall"]
        self.assertEqual(m8_gui.delta(original, local)[1],
                         {"entity_id": "wall", "field": "delete", "value": True})

    def test_cli_envelope(self):
        params = {"action": "propose", "connection_id": "copy-1", "sequence": 1, "changes": [
            {"entity_id": "lamp", "field": "visible", "value": False}]}
        config = {"workspace": "demo", "branch": "work"}
        req = m8_gui.packet(config, "game.edit.sync", "tower", params, "r1")
        validate(req)
        self.assertEqual(req["branch"], "work")
        self.assertEqual(req["base_revision"], "r1")
        self.assertEqual(req["targets"], ["tower"])
        self.assertEqual(req["request_id"], req["options"]["idempotency_key"])
        self.assertNotEqual(req["request_id"], m8_gui.packet(config, "game.edit.sync",
                                                              "tower", params, "r1")["request_id"])
