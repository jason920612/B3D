"""以獨立連線檢查欄位合併、衝突持久化、局部復原與資產界線。"""

import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from b3d import B3DError, assets, store
from b3d import collab_store as ledger


class CollaborationTests(unittest.TestCase):
    scene = "city_main"
    building = "city/west/homes/lot-01"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        store.init(self.root, "協作")
        self.world = self.publish()
        self.start = self.world["revision"]

    def publish(self, name="city", *, buildings=None, bindings=None):
        if buildings is None:
            buildings = [{"id": self.building, "facade": "blue"}]
        model = {"buildings": buildings, "bindings": bindings or [], "summary": {}}
        with closing(store.connect(self.root)) as db, store.transaction(db):
            current = store.world(db, name)
            plan = {"plan_id": uuid4().hex, "world_id": name, "source": {}, "model": model,
                    "world_revision": current and current["world_revision"], "base_revision": store.head(db)}
            store.save_plan(db, plan)
            return store.publish(db, plan, {"blend": str(self.root / (name + ".blend"))})

    def read(self):
        return ledger.status(self.root, self.scene)

    def change(self, value, base=None, field="facade"):
        return ledger.edit(self.root, self.scene, "AI", base or self.start, self.building, field, value)

    def test_merge_resolve_undo(self):
        self.change(2, field="scale")
        self.publish("coast")
        first = self.change("brick")
        camera = ledger.edit(self.root, self.scene, "GUI", self.start, "camera", "ortho_scale", 1.5)
        with self.assertRaises(B3DError) as err:
            self.change("#abc123")
        self.assertEqual(err.exception.code, "REVISION_CONFLICT")
        state = self.read()
        self.assertEqual(state["revision"], camera["revision"])
        self.assertEqual(state["world_revision"], self.world["world_revision"])
        self.assertEqual(state["fields"][self.building], {"facade": "brick", "scale": 2})
        candidate, = state["conflicts"]
        self.assertEqual(candidate, err.exception.details)
        self.assertEqual(candidate["current_edit_id"], first["edit_id"])
        self.assertEqual(candidate["base"], "blue")
        self.assertEqual(candidate["proposed"], "#ABC123")
        merged = ledger.resolve(self.root, self.scene, "human", candidate["conflict_id"], "proposed")
        self.assertEqual(self.read()["fields"][self.building]["facade"], "#ABC123")
        ledger.undo(self.root, self.scene, "human", merged["edit_id"])
        final = self.read()
        self.assertEqual(final["fields"], state["fields"])
        self.assertEqual(final["conflicts"], [])
        self.assertEqual(final["history"][-1]["parent"], merged["revision"])

    def test_midair_change_after_conflict(self):
        self.change("brick")
        with self.assertRaises(B3DError) as err:
            self.change("blue")
        cid = err.exception.details["conflict_id"]
        self.change("#123456", self.read()["revision"])
        with self.assertRaises(B3DError):
            ledger.resolve(self.root, self.scene, "a", cid, "proposed")
        ledger.resolve(self.root, self.scene, "a", cid, "current")
        self.assertEqual(self.read()["fields"][self.building]["facade"], "#123456")
        self.assertFalse(self.read()["conflicts"])

    def test_undo_cannot_overwrite_later_edits(self):
        first = self.change("brick")
        self.change("#123456", first["revision"])
        with self.assertRaises(B3DError):
            ledger.undo(self.root, self.scene, "GUI", first["edit_id"])
        self.assertEqual(self.read()["conflicts"][0]["proposed"], "blue")
        self.assertEqual(self.read()["fields"][self.building]["facade"], "#123456")

    def test_invalid_inputs(self):
        for field, value in [("facade", "cyan"), ("scale", True), ("scale", float("nan")),
                             ("scale", 0), ("driver", "python")]:
            with self.assertRaises(B3DError):
                self.change(value, field=field)
        with self.assertRaises(B3DError):
            self.change("brick", "rev_unknown")
        self.assertEqual(self.read()["revision"], self.start)

    def test_rebuild_overlap(self):
        self.change(2, field="scale")
        self.publish()
        self.assertEqual(self.read()["fields"][self.building]["scale"], 2)
        with self.assertRaises(B3DError):
            self.change("brick")
        with self.assertRaises(B3DError) as err:
            self.publish(buildings=[])
        self.assertEqual(err.exception.code, "REVISION_CONFLICT")
        self.assertEqual(self.read()["fields"][self.building]["scale"], 2)

    def test_asset_facade_protected(self):
        with closing(store.connect(self.root)) as db, store.transaction(db):
            assets.ensure(db)
            db.execute("INSERT INTO asset_versions VALUES ('paint','v1',?)", ('{"color":"#ff0000"}',))
            db.execute("INSERT INTO asset_heads VALUES ('paint','v1')")
            db.execute("INSERT INTO asset_links VALUES (?,'city','paint','v1','fixed',NULL)", (self.building,))
            bindings = assets.snapshot(db, "city")
        published = self.publish(bindings=bindings)
        binding = {"asset_id": "paint", "target": self.building, "version": "v1", "color": "#ff0000"}
        self.assertEqual(self.read()["bindings"], [binding])
        with self.assertRaises(B3DError) as err:
            self.change("brick", published["revision"])
        self.assertEqual(err.exception.details["operation"], "asset.override")
