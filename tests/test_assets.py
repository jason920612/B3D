import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from b3d import B3DError, assets, store


class AssetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        store.init(self.root, "test")
        with closing(store.connect(self.root)) as db, store.transaction(db):
            for city in ("city", "coast"):
                model = {"summary": {}, "buildings": [{"id": city + "/west/homes/lot-01"}]}
                plan = {"plan_id": city, "world_id": city, "source": {}, "model": model,
                        "base_revision": store.head(db), "world_revision": None}
                store.save_plan(db, plan)
                store.publish(db, plan, {"blend": city + ".blend"})
        render = patch("b3d.assets_render.materialize", return_value={"blend": "new.blend"})
        self.materialize = render.start()
        self.addCleanup(render.stop)
        self.initial = self.call("create", color="#102030")

    def call(self, op, world=None, *, base=None, **params):
        if world:
            params["object_id"] = world + "/west/homes/lot-01"
        request = {"operation": "asset." + op, "targets": ["wall"], "parameters": params}
        if base:
            request["base_revision"] = base
        return assets.dispatch(self.root, request)

    def test_tracking_pins_until_sync_inherits_after_clear(self):
        fixed = self.call("link", "city")
        self.call("link", "coast", mode="tracking")
        self.call("override", "coast", color="#Ffac54")
        latest = self.call("update", color="#bacdef")
        self.assertEqual([b["pending"] for b in latest["bindings"]], [False, True])
        self.assertEqual(latest["bindings"][0]["color"], "#102030")
        self.assertEqual(self.call("sync", "coast")["bindings"][0]["color"], "#ffac54")
        self.assertEqual(self.call("override", "coast", color="inherit")["bindings"][0]["color"],
                         "#bacdef")
        with self.assertRaises(B3DError):
            self.call("sync", "city")
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.world(db, "city")["world_revision"], fixed["world_revision"])
        self.assertEqual(self.call("unlink", "coast")["bindings"], [])
        self.assertEqual(len(self.call("inspect")["bindings"]), 1)

    def test_rollback_keeps_previous_reference(self):
        self.call("link", "city")
        before = self.call("inspect")
        with patch("b3d.store.publish", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.call("unlink", "city")
        self.assertEqual(self.call("inspect"), before)

    def test_concurrent_change_cannot_replace_newer_binding(self):
        self.call("link", "city")
        def race(*args):
            self.materialize.side_effect = None
            self.call("override", "city", color="#bbbbbb")
            return {"blend": "stale.blend"}
        self.materialize.side_effect = race
        with self.assertRaises(B3DError) as ctx:
            self.call("override", "city", color="#aaaaaa")
        self.assertEqual(ctx.exception.code, "REVISION_CONFLICT")
        self.assertEqual(self.call("inspect")["bindings"][0]["color"], "#bbbbbb")

    def test_stale_and_missing_rejected_before_render(self):
        self.call("update", color="#ffffff")
        with self.assertRaises(B3DError):
            self.call("link", "city", base=self.initial["revision"])
        with self.assertRaises(B3DError):
            self.call("link", "city", version="no-such-version")
        self.materialize.assert_not_called()
        old = self.call("link", "city", version=self.initial["version"])
        self.assertEqual(old["bindings"][0]["color"], "#102030")
        with closing(store.connect(self.root)) as db:
            with self.assertRaises(B3DError):
                assets.validate_plan(db, {"world_id": "city", "model": {}})
