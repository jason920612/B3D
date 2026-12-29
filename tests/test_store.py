"""P02 工作空間與原子提交測試。"""

import json
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from b3d import B3DError, store


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "場景 #1"
        self.original = store.init(self.root, "試作")
        self.db = store.connect(self.root)
        self.addCleanup(self.db.close)

    def prepare(self, plan_id, world_id="city", conflicts=None):
        current = store.world(self.db, world_id)
        sample = Path(__file__).resolve().parents[1] / "examples/city/world.json"
        source = json.loads(sample.read_text(encoding="utf-8"))
        source["id"] = world_id
        candidate = {
            "plan_id": plan_id, "world_id": world_id,
            "base_revision": store.head(self.db),
            "world_revision": current["world_revision"] if current else None,
            "source": source, "model": {"summary": {"buildings": 10},
                                       "conflicts": conflicts or []},
        }
        store.save_plan(self.db, candidate)
        return candidate

    def test_reopen_preserves_source_and_original_plan(self):
        plan = self.prepare("a")
        with store.transaction(self.db):
            published = store.publish(self.db, plan, {"blend": "a.blend"})
        self.db.close()
        reopened = store.init(self.root, "試作")
        self.assertEqual(reopened["workspace_id"], self.original["workspace_id"])
        self.assertEqual(reopened["revision"], published["revision"])
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.plan(db, "a"), plan)
            self.assertEqual(store.world(db, "city"), published)
            self.assertEqual(published["source"], plan["source"])
            self.assertEqual(published["scene_id"], "city_main")
            self.assertEqual(published["source"]["overrides"][0]["value"]["asset"], "blue")
            with self.assertRaises(B3DError):
                store.init(self.root, "其他名稱")

    def test_rejects_unknown_and_mutated_plans(self):
        plan = self.prepare("a")
        with self.assertRaises(B3DError) as err:
            store.plan(self.db, "absent")
        self.assertEqual(err.exception.code, "NOT_FOUND")
        plan["source"]["overrides"].clear()
        with self.assertRaises(B3DError):
            store.save_plan(self.db, plan)
        with self.assertRaises(B3DError), store.transaction(self.db):
            store.publish(self.db, plan, {})
        self.assertTrue(store.plan(self.db, "a")["source"]["overrides"])
        self.assertEqual(store.worlds(self.db), [])

    def test_competing_and_unrelated_worlds(self):
        a = self.prepare("a")
        b = self.prepare("b", "park")
        with store.transaction(self.db):
            first = store.publish(self.db, a, {})
        with closing(store.connect(self.root)) as other, store.transaction(other):
            second = store.publish(other, b, {})
        self.assertEqual(store.head(self.db), second["revision"])
        self.assertEqual(store.worlds(self.db), [first, second])
        candidate = self.prepare("c")
        rival = self.prepare("d")
        with closing(store.connect(self.root)) as other, store.transaction(other):
            newest = store.publish(other, candidate, {})
        with self.assertRaises(B3DError) as err, store.transaction(self.db):
            store.publish(self.db, rival, {})
        self.assertEqual(err.exception.code, "REVISION_CONFLICT")
        self.assertEqual(err.exception.details["actual"], newest["world_revision"])
        self.assertEqual(store.world(self.db, "city"), newest)
        self.assertEqual(store.plan(self.db, "a"), a)

    def test_atomic_rollback_including_caller_changes(self):
        self.db.execute("CREATE TABLE tasks (status TEXT)")
        plan = self.prepare("a")
        with self.assertRaises(RuntimeError):
            store.publish(self.db, plan, {})
        with closing(store.connect(self.root)) as reader:
            with self.assertRaisesRegex(RuntimeError, "interrupted"), store.transaction(self.db):
                store.publish(self.db, plan, {})
                self.db.execute("INSERT INTO tasks VALUES ('succeeded')")
                self.assertIsNone(store.world(reader, "city"))
                raise RuntimeError("interrupted")
            self.assertEqual(store.head(reader), self.original["revision"])
            self.assertEqual(reader.execute("SELECT count(*) FROM tasks").fetchone()[0], 0)
            self.assertIsNone(store.world(reader, "city"))
        with store.transaction(self.db):
            store.publish(self.db, plan, {})

    def test_unresolved_override_blocks_publish(self):
        blocked = self.prepare("b", conflicts=[{"target": "city/west/homes/lot-01"}])
        with self.assertRaises(B3DError) as err, store.transaction(self.db):
            store.publish(self.db, blocked, {})
        self.assertEqual(err.exception.code, "REVISION_CONFLICT")
        self.assertEqual(store.head(self.db), self.original["revision"])
        self.assertIsNone(store.world(self.db, "city"))

    def test_missing_workspace_does_not_create_files(self):
        other = self.root / "uninitialized"
        with self.assertRaises(B3DError) as err:
            store.connect(other)
        self.assertEqual(err.exception.code, "NOT_FOUND")
        self.assertFalse(other.exists())

    def test_shared_revision_and_rollback(self):
        plan = self.prepare("a")
        with self.assertRaises(RuntimeError):
            store.advance(self.db, actor="AI", operation="collab.edit")
        with store.transaction(self.db):
            edit = store.advance(self.db, actor="AI", operation="collab.edit",
                                 details={"id": "物件"})
        with self.assertRaises(RuntimeError), store.transaction(self.db):
            store.advance(self.db, actor="AI", operation="asset.update")
            raise RuntimeError()
        self.assertEqual(store.head(self.db), edit)
        record = self.db.execute("SELECT parent,artifacts FROM revisions WHERE revision=?",
                                 (edit,)).fetchone()
        self.assertEqual(record["parent"], self.original["revision"])
        self.assertEqual(json.loads(record["artifacts"])["details"], {"id": "物件"})
        with store.transaction(self.db):
            saved = store.publish(self.db, plan, {})
        self.assertEqual(self.db.execute("SELECT parent FROM revisions WHERE revision=?",
                                         (saved["revision"],)).fetchone()[0], edit)
