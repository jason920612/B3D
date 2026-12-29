"""工作空間遷移的版本與完整性檢查。原生檔求值另見 test_migration_blender。"""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, migration, store


class MigrationTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.base = Path(sandbox.name).resolve()
        self.root = self.base / "來源"
        self.copy = self.base / "遷移副本"
        self.original = store.init(self.root, "primary")
        self.target = dict(profile="official", version="4.5.18", build_id="sha256:target")
        self.enterContext(patch.object(migration, "_target", return_value=self.target))
        self.enterContext(patch.object(migration.engine, "verify"))

    def run_copy(self, dest=None, **kwargs):
        return migration.dispatch(self.root, {"operation": "workspace.migrate",
                                  "parameters": {"path": str(dest or self.copy)}, **kwargs})

    def test_preserves_source_and_existing_directories(self):
        for target in (self.root, self.root / "nested", self.base):
            with self.assertRaises(B3DError) as exc:
                self.run_copy(target)
            self.assertEqual(exc.exception.code, "REVISION_CONFLICT")
        with self.assertRaises(B3DError) as exc:
            self.run_copy(base_revision="rev_wrong")
        self.assertEqual(exc.exception.code, "REVISION_CONFLICT")
        result = self.run_copy(base_revision=self.original["revision"])
        self.assertEqual(result["rollback"]["revision"], self.original["revision"])
        with closing(store.connect(self.copy)) as db:
            self.assertEqual(result["revision"], store.head(db))

    def test_missing_build_is_never_replaced_implicitly(self):
        with closing(store.connect(self.root)) as db, store.transaction(db):
            plan = dict(base_revision=store.head(db), world_revision=None, plan_id="plan_one",
                        world_id="old", model={"summary": {}, "engine": {"build_id": "sha256:absent"}},
                        source={})
            store.save_plan(db, plan)
            store.publish(db, plan, {"blend": "absent.blend"})
        missing = B3DError("REVISION_CONFLICT", "missing")
        with patch.object(migration.forge_channel, "resolve", side_effect=missing):
            plan = migration.dispatch(self.root, {"operation": "workspace.preflight"})
            self.assertFalse(plan["compatible"])
            self.assertEqual(plan["missing"][0]["source_build_id"], "sha256:absent")
            with self.assertRaises(B3DError) as exc:
                self.run_copy()
        self.assertEqual(exc.exception.code, "MISSING_DEPENDENCY")
        self.assertFalse(self.copy.exists())

    def test_edit_after_snapshot_aborts_copy(self):
        def edit(*args):
            with closing(store.connect(self.root)) as db, store.transaction(db):
                store.advance(db, actor="user", operation="edit")
        with patch.object(migration, "_install_locks", side_effect=edit):
            with self.assertRaises(B3DError) as exc:
                self.run_copy()
        self.assertEqual(exc.exception.code, "REVISION_CONFLICT")
        self.assertFalse(self.copy.exists())
        with closing(store.connect(self.root)) as db:
            self.assertNotEqual(store.head(db), self.original["revision"])
