"""Causeway 原始配方、M8 可重建性和既有工作區隔離。"""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import game, store
from b3d.m20 import digest, world_data
from scripts import m20_causeway_worlds as cw


class CausewayWorlds(unittest.TestCase):
    def test_two_workspaces_and_index(self):
        with TemporaryDirectory() as tmp, patch.object(cw.tempfile, "gettempdir", return_value=tmp):
            first = None
            for key in ("first", "second"):
                ws = Path(tmp, key)
                store.init(ws, key)
                record = cw.compile_worlds(ws, cw.ROOT)
                assets = game.data_root(ws, "main") / "assets"
                self.assertEqual({p.name for p in assets.iterdir()}, {"blocks", "manifests", "worlds"})
                worlds, payloads = world_data(assets, ["coast", "gate", "lamp"])
                self.assertEqual(worlds["coast"]["source"], "embedded")
                self.assertEqual(record, {k: worlds[k] for k in ("lamp", "gate")})
                if first is not None:
                    self.assertEqual((record, payloads), first)
                first = record, payloads
                for name in record:
                    raw = payloads["worlds/" + digest(name.encode()) + ".json"]
                    self.assertNotIn(tmp.encode(), raw)
                    self.assertEqual(digest(raw), record[name]["content_sha256"])
                    scene = json.loads(raw)
                    self.assertEqual(scene["_b3d_world"]["world_id"], name)
                    if name == "gate":
                        self.assertIn("tower_door", scene["nodes"])
                    else:
                        self.assertEqual(scene["nodes"]["causeway_lantern"]["light"]["unit"], "cd")
                with self.assertRaises(FileExistsError):
                    cw.compile_worlds(ws, cw.ROOT)
                self.assertEqual((worlds, payloads), world_data(assets, ["coast", "gate", "lamp"]))
            worlds["coast"]["world_revision"] = "1" * 64
            index = Path(tmp, "index.json")
            data = dict(entry_world_id="coast", worlds=worlds, targets=sorted(worlds))
            index.write_bytes(json.dumps(dict(data, release_id=digest(data))).encode())
            self.assertEqual(cw.verify_worlds(index, cw.ROOT)["worlds"], record)
            worlds["gate"]["content_sha256"] = "0" * 64
            index.write_bytes(json.dumps(dict(data, release_id=digest(data))).encode())
            with self.assertRaisesRegex(ValueError, "content mismatch"):
                cw.verify_worlds(index, cw.ROOT)

    def test_unapproved_geometry_and_occupied_sandbox(self):
        with TemporaryDirectory() as tmp, patch.object(cw.tempfile, "gettempdir", return_value=tmp):
            source = Path(tmp)
            file = source / cw.INPUTS[1]
            file.parent.mkdir(parents=True)
            file.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "Unapproved"):
                cw._build(source)
            occupied = source / ("b3d-cw-" + cw.RECIPE[:12])
            occupied.mkdir()
            sentinel = occupied / "mine"
            sentinel.write_bytes(b"previous")
            with self.assertRaises(FileExistsError):
                cw._build(cw.ROOT)
            self.assertEqual(sentinel.read_bytes(), b"previous")
