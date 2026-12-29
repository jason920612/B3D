"""工作空間快照搬移。只以臨時工作空間的資料列與小型檔案驗證封裝。"""
import hashlib
import json
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b3d import B3DError, assets, bundle, collab_store, store


class BundleTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.src, self.pack, self.dst = base / "原件", base / "pack", base / "新 工作區"
        self.ws = store.init(self.src, "試作")
        with closing(store.connect(self.src)) as db, store.transaction(db):
            assets.ensure(db)
            db.execute("INSERT INTO asset_versions VALUES (?,?,?)",
                       ("wall", "v1", '{"color":"#aa20aa"}'))
            db.execute("INSERT INTO asset_heads VALUES ('wall','v1')")
            db.execute("INSERT INTO asset_links VALUES ('city/home','city','wall','v1','fixed','#334455')")
            for name in ("city", "beach"):
                plan = dict(plan_id=name, world_id=name, base_revision=store.head(db),
                            world_revision=None, source={"id": name}, model={
                                "summary": {}, "bindings": assets.snapshot(db, name),
                                "buildings": [{"id": name + "/home"}]})
                store.save_plan(db, plan)
                blend = self.src / ".b3d" / (name + ".blend")
                blend.write_bytes(name.encode())
                store.publish(db, plan, {"blend": str(blend)})
            collab_store.ensure_schema(db)
            db.execute("INSERT INTO collab_events VALUES (1,'city_main','edit','{}')")
            self.head = store.advance(db, actor="A", operation="test")
            self.original = store.world(db, "city")
        self.report = self.transfer("export", self.src)

    def transfer(self, action, root):
        return bundle.dispatch(root, {"operation": "workspace." + action,
                                     "parameters": {"path": str(self.pack)}})

    def test_roundtrip(self):
        report = self.transfer("import", self.dst)
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["workspace_id"], self.ws["workspace_id"])
        with closing(store.connect(self.dst)) as db:
            self.assertEqual(store.head(db), self.head)
            city = store.world(db, "city")
            blend = Path(city["artifacts"]["blend"])
            self.assertTrue(blend.is_relative_to(self.dst))
            self.assertEqual(blend.read_bytes(), b"city")
            self.assertEqual(city["model"], self.original["model"])
            self.assertEqual(city["world_revision"], self.original["world_revision"])
            self.assertEqual(assets.snapshot(db, "city")[0]["color"], "#334455")
            self.assertEqual(db.execute("SELECT edit_id FROM collab_events").fetchone()[0], "edit")
        with self.assertRaises(B3DError):
            self.transfer("import", self.dst)
        with self.assertRaises(B3DError):
            self.transfer("export", self.src)

    def test_missing_payload_blocks_only_city(self):
        (self.pack / self.report["assets"][0]["path"]).unlink()
        report = self.transfer("import", self.dst)
        self.assertEqual(report["affected_worlds"], ["city"])
        with closing(store.connect(self.dst)) as db:
            self.assertEqual(assets.snapshot(db, "beach"), [])
            with self.assertRaises(B3DError) as err:
                assets.snapshot(db, "city")
            self.assertEqual(err.exception.code, "MISSING_DEPENDENCY")
            self.assertEqual(err.exception.details["missing"][0]["version"], "v1")
            self.assertIsNotNone(store.world(db, "city"))

    def test_modified_payload_rejected_before_publication(self):
        (self.pack / self.report["assets"][0]["path"]).write_bytes(b"{}")
        with self.assertRaises(B3DError):
            self.transfer("import", self.dst)
        self.assertFalse(self.dst.exists())

    def test_reject_nonlocal_path_even_with_updated_digest(self):
        path = self.pack / "workspace.json"
        data = json.loads(path.read_bytes())
        revision = next(row for row in data["revisions"] if row["world_id"] == "city")
        revision["artifacts"] = '{"blend":"../original.blend"}'
        path.write_bytes(json.dumps(data).encode())
        manifest = self.pack / "manifest.json"
        index = json.loads(manifest.read_bytes())
        index["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        manifest.write_bytes(json.dumps(index).encode())
        with self.assertRaises(B3DError):
            self.transfer("import", self.dst)
        self.assertFalse(self.dst.exists())
