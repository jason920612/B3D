"""任務排程與發布測試。以隔離的引擎替身控制競態時點。"""
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, engine, store, tasks


class TaskTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = store.init(self.root, "demo")["revision"]
        self.launch = self.enterContext(patch.object(tasks, "_launch"))
        self.build = self.enterContext(patch.object(engine, "build", return_value={
            "blend": "scene.blend", "preview": "preview.png"}))
        self.plan("a")

    def plan(self, name, conflicts=None):
        with closing(store.connect(self.root)) as db:
            store.save_plan(db, {
                "plan_id": name, "world_id": name, "base_revision": self.base,
                "world_revision": None, "source": {"nodes": [{"scope": "tile"}]},
                "model": {"summary": {}, "tiles": [{}, {}], "conflicts": conflicts or []}
            })

    def enqueue(self, name="a", **options):
        return tasks.submit(self.root, name, {"async": True, **options})["task_id"]

    def test_idempotency_survives_publish_and_synchronous_replay(self):
        task = self.enqueue(idempotency_key="key")
        self.assertEqual(task, self.enqueue(idempotency_key="key"))
        tasks.run(self.root, task)
        result = tasks.submit(self.root, "a", {"idempotency_key": "key"})
        self.assertEqual(result["task_id"], task)
        self.assertEqual(result["counts"]["succeeded"], 2)
        self.assertEqual(result["scene_id"], "a_main")
        self.assertEqual(result["result"]["artifacts"], self.build.return_value)
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.head(db), result["revision"])
        with self.assertRaises(B3DError) as exc:
            self.enqueue("different", idempotency_key="key")
        self.assertEqual(exc.exception.code, "IDEMPOTENCY_CONFLICT")
        self.launch.assert_called_once()

    def test_bounded_queue_cancellation_and_retry(self):
        self.plan("b")
        self.plan("c")
        first, second, third = [self.enqueue(name) for name in "abc"]
        self.assertEqual(self.launch.call_count, 2)
        self.assertEqual(tasks.get(self.root, third)["status"], "queued")
        self.build.side_effect = lambda *_: tasks.cancel(self.root, first)
        tasks.run(self.root, first)
        self.assertEqual(tasks.get(self.root, first)["status"], "cancelled")
        self.assertEqual(tasks.get(self.root, third)["status"], "running")
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.head(db), self.base)
        self.build.side_effect = None
        retry = tasks.retry(self.root, first)
        self.assertEqual(retry["retry_of"], first)
        for task in (second, third, retry["task_id"]):
            tasks.run(self.root, task)
            self.assertEqual(tasks.get(self.root, task)["status"], "succeeded")
        self.assertEqual(tasks.cancel(self.root, second)["status"], "succeeded")

    def test_atomic_rollback_on_publish_error(self):
        task = self.enqueue(idempotency_key="rollback")
        original = store.publish

        def interrupt(*args):
            original(*args)
            raise RuntimeError("interrupted before task success")

        with patch.object(store, "publish", interrupt):
            tasks.run(self.root, task)
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.head(db), self.base)
        with self.assertRaises(B3DError) as exc:
            tasks.submit(self.root, "a", {"idempotency_key": "rollback"})
        self.assertEqual(exc.exception.details["task_id"], task)
        self.assertEqual(tasks.list_tasks(self.root)["items"][0]["status"], "failed")

    def test_stale_plan_and_unresolved_override(self):
        self.plan("conflict", ["missing"])
        with self.assertRaises(B3DError) as exc:
            self.enqueue("conflict")
        self.assertEqual(exc.exception.code, "REVISION_CONFLICT")
        first, second = self.enqueue(), self.enqueue()
        tasks.run(self.root, first)
        tasks.run(self.root, second)
        self.assertEqual(tasks.get(self.root, second)["error"]["code"], "REVISION_CONFLICT")
        self.build.assert_called_once()

    def test_expired_worker_cannot_publish(self):
        task = self.enqueue()
        with closing(store.connect(self.root)) as db:
            db.execute("UPDATE tasks SET lease=0 WHERE task_id=?", (task,))
        self.assertEqual(tasks.get(self.root, task)["error"]["code"], "WORKER_LOST")
        replacement = tasks.retry(self.root, task)["task_id"]
        tasks.run(self.root, task)
        tasks.run(self.root, replacement)
        self.build.assert_called_once()
        self.assertEqual(tasks.get(self.root, replacement)["status"], "succeeded")
