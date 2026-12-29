"""A12。以隔離工作空間驗證租約、暫存摘要及交易接手。"""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import engine, store, tasks


class Interrupted(BaseException):
    """模擬未到達回覆的工作程序。真實程序測試另見 scripts/recovery_demo.py。"""


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = store.init(self.root, "recovery")["revision"]
        self.launch = self.enterContext(patch.object(tasks, "_launch"))
        self.build = self.enterContext(patch.object(engine, "build", side_effect=self.render))
        self.db = self.enterContext(closing(store.connect(self.root)))
        store.save_plan(self.db, {"plan_id":"plan", "world_id":"city", "world_revision":None,
                                  "base_revision":self.base, "source":{}, "model":{"summary":{}}})
        self.options = {"async":True, "idempotency_key":"a12"}
        self.task = tasks.submit(self.root, "plan", self.options)["task_id"]

    def render(self, model, directory):
        paths = {"blend": str(directory / "scene.blend"), "preview":str(directory / "preview.png")}
        for path in paths.values():
            Path(path).write_bytes(b"original")
        return {**paths, "engine":{"version":"test"}}

    def expire(self):
        self.db.execute("UPDATE tasks SET lease=0 WHERE task_id=?", (self.task,))

    def interrupt(self):
        normal = tasks._finish_candidate

        def stop(db, row):
            normal(db, row)
            self.assertEqual(tasks._lookup(db, self.task)["status"], "succeeded")
            raise Interrupted()

        with patch.object(tasks, "_finish_candidate", stop), self.assertRaises(Interrupted):
            tasks.run(self.root, self.task)
        self.assertEqual(store.head(self.db), self.base)
        self.assertEqual(tasks._lookup(self.db, self.task)["status"], "staged")

    def test_same_key_reuses_durable_candidate(self):
        self.interrupt()
        replay = tasks.submit(self.root, "plan", self.options)
        self.assertEqual(replay["task_id"], self.task)
        self.assertEqual(replay["status"], "succeeded")
        self.assertEqual(tasks.submit(self.root, "plan", {"idempotency_key":"a12"}), replay)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM revisions WHERE plan_id='plan'").fetchone()[0], 1)
        self.build.assert_called_once()

    def test_changed_candidate_not_published(self):
        self.interrupt()
        (tasks._directory(self.root, self.task) / "scene.blend").write_bytes(b"modified")
        result = tasks.get(self.root, self.task)
        self.assertEqual(result["error"]["code"], "EXECUTION_FAILED")
        self.assertEqual(store.head(self.db), self.base)

    def test_stale_worker_loses_publication_and_failure_rights(self):
        def delayed(model, directory):
            self.expire()
            info = tasks.get(self.root, self.task)
            self.assertEqual(info["status"], "running")
            self.launch.assert_called_with(self.root, self.task, 1)
            raise RuntimeError("old worker")

        self.build.side_effect = delayed
        tasks.run(self.root, self.task)
        self.assertEqual(tasks.get(self.root, self.task)["status"], "running")
        self.build.side_effect = self.render
        tasks.run(self.root, self.task, 0)
        self.assertEqual(self.build.call_count, 1)
        tasks.run(self.root, self.task, 1)
        result = tasks.get(self.root, self.task)
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(Path(result["artifacts"]["blend"]).parent, tasks._directory(self.root, self.task, 1))

    def test_reassignment_is_bounded(self):
        self.expire()
        self.assertEqual(tasks.get(self.root, self.task)["status"], "running")
        self.expire()
        self.assertEqual(tasks.get(self.root, self.task)["error"]["code"], "WORKER_LOST")
        self.assertEqual(self.launch.call_count, 2)
