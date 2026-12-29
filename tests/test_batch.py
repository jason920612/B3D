"""A09：控制工作程序完成時機，保留真實的排程、SQLite 租約與發布交易。"""
from collections import deque
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, batch, engine, resources, store, tasks


class BatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.base = store.init(self.root, "batch")["revision"]
        self.pending = deque()
        self.peak = 0
        # 受控主機可同時容納兩個租約，避免 CI 環境可用記憶體改變測試條件。
        capacity = 8 * 1024 ** 3
        sample = (4, capacity, capacity, capacity, capacity)
        self.sample = self.enterContext(patch.object(resources, "_sample", return_value=sample))
        self.enterContext(patch.object(tasks, "_launch", self.launch))
        self.build = self.enterContext(patch.object(engine, "build", side_effect=self.artifacts))

    @staticmethod
    def artifacts(model, directory):
        blend, preview = directory / "scene.blend", directory / "preview.png"
        blend.write_bytes(b"BLENDER" + model["world_id"].encode())
        preview.write_bytes(b"\x89PNG\r\n\x1a\n" + model["world_id"].encode())
        return {"owner": "batch", "blend": str(blend), "preview": str(preview)}

    def launch(self, root, task_id):
        self.pending.append(task_id)
        self.peak = max(self.peak, len(self.pending))

    def drain(self):
        while self.pending:
            tasks.run(self.root, self.pending.popleft())

    def steps(self, n):
        steps = []
        with closing(store.connect(self.root)) as db, store.transaction(db):
            for i in range(n):
                world = f"city_{i:03}"
                plan_id = f"plan_{i:03}"
                store.save_plan(db, {
                    "plan_id": plan_id, "world_id": world, "base_revision": self.base,
                    "world_revision": None, "source": {"nodes": []},
                    "model": {"world_id": world, "summary": {}, "tiles": [], "conflicts": []}
                })
                steps.append({"id": f"s{i}", "operation": "world.build",
                              "targets": [world], "parameters": {"plan_id": plan_id}})
        return steps

    def submit(self, steps, **options):
        result = batch.dispatch(self.root, {
            "operation": "batch.run", "parameters": {"steps": steps},
            "options": {"async": True, **options}})
        return result["task_id"]

    def pages(self, task_id):
        options = {"limit": 7}
        seen = set()
        while True:
            page = tasks.get(self.root, task_id, options=options)
            self.assertLessEqual(len(page["items"]), options["limit"])
            yield from page["items"]
            cursor = page["next_cursor"]
            if cursor is None:
                return
            self.assertNotIn(cursor, seen)
            seen.add(cursor)
            options["cursor"] = cursor

    def check_late_conflict(self, atomic):
        steps = self.steps(100)
        task_id = self.submit(steps, atomic=atomic)
        targets = {s["targets"][0]: s["parameters"]["plan_id"] for s in steps}
        initial = {row["world_id"]: row["task_id"] for row in self.pages(task_id)}
        self.assertEqual(set(initial), set(targets))
        self.assertEqual(len(set(initial.values())), len(targets))

        # 在最後一個引擎呼叫和發布之間插入另一位操作者的寫入。
        snapshots = []

        def competing_build(model, directory):
            if self.build.call_count == len(steps):
                target = model["world_id"]
                with closing(store.connect(self.root)) as db, store.transaction(db):
                    rival = store.plan(db, targets[target])
                    rival["plan_id"] = "rival"
                    store.save_plan(db, rival)
                    snapshots.append((target, len(store.worlds(db))))
                    store.publish(db, rival, {"owner": "rival"})
            return self.artifacts(model, directory)

        self.build.side_effect = competing_build
        self.drain()
        self.assertEqual(self.peak, 2)
        self.assertEqual(self.build.call_count, len(steps))
        (conflicted, visible), = snapshots
        self.assertEqual(visible, 0 if atomic else 99)
        result = tasks.get(self.root, task_id)
        self.assertEqual(result["status"], "failed" if atomic else "partial")
        items = list(self.pages(task_id))
        self.assertEqual(len(items), len(steps))
        self.assertEqual({row["world_id"]: row["task_id"] for row in items}, initial)
        self.assertEqual(sum(row["status"] == "succeeded" for row in items), visible)
        failed = next(row for row in items if row["world_id"] == conflicted)
        self.assertEqual(failed["error"]["code"], "REVISION_CONFLICT")
        with closing(store.connect(self.root)) as db:
            worlds = store.worlds(db)
            self.assertEqual(len(worlds), visible + 1)
            self.assertEqual(store.world(db, conflicted)["artifacts"]["owner"], "rival")
            self.assertEqual(sum(w["artifacts"]["owner"] == "batch" for w in worlds), visible)

    def test_a09_independent(self):
        self.check_late_conflict(atomic=False)

    def test_a09_atomic(self):
        self.check_late_conflict(atomic=True)

    def test_duplicate_target_rejected_before_launch(self):
        steps = self.steps(2)
        steps.append(dict(steps[0], id="duplicate"))
        with self.assertRaises(B3DError) as exc:
            self.submit(steps)
        self.assertEqual(exc.exception.code, "INVALID_ARGUMENT")
        self.assertFalse(self.pending)

    def test_idempotency_after_atomic_publish(self):
        steps = self.steps(3)
        task_id = self.submit(steps, atomic=True, idempotency_key="once")
        self.drain()
        self.assertEqual(tasks.get(self.root, task_id)["status"], "succeeded")
        self.assertEqual(self.submit(steps, atomic=True, idempotency_key="once"), task_id)
        self.assertFalse(self.pending)
        with self.assertRaises(B3DError) as exc:
            self.submit(steps, atomic=False, idempotency_key="once")
        self.assertEqual(exc.exception.code, "IDEMPOTENCY_CONFLICT")
        with closing(store.connect(self.root)) as db:
            self.assertEqual(len(store.worlds(db)), len(steps))

    def test_cancel_partial_and_retry_only_unpublished(self):
        task_id = self.submit(self.steps(5))
        tasks.run(self.root, self.pending.popleft())
        tasks.cancel(self.root, task_id)
        self.drain()
        self.assertEqual(tasks.get(self.root, task_id)["status"], "partial")
        with closing(store.connect(self.root)) as db:
            first, = store.worlds(db)
        retry = tasks.retry(self.root, task_id)["task_id"]
        self.assertNotEqual(task_id, retry)
        self.drain()
        self.assertEqual(tasks.get(self.root, retry)["status"], "succeeded")
        self.assertEqual(self.build.call_count, 5)
        with closing(store.connect(self.root)) as db:
            self.assertEqual(len(store.worlds(db)), 5)
            self.assertEqual(store.world(db, first["world_id"]), first)

    def test_expired_worker_cannot_publish_twice(self):
        task_id = self.submit(self.steps(2))
        stale = self.pending.popleft()
        with closing(store.connect(self.root)) as db:
            db.execute("UPDATE tasks SET lease=0 WHERE task_id=?", (stale,))
        tasks.get(self.root, task_id)
        self.drain()
        self.assertEqual(tasks.get(self.root, task_id)["status"], "partial")
        retry = tasks.retry(self.root, task_id)["task_id"]
        tasks.run(self.root, stale)
        self.drain()
        self.assertEqual(self.build.call_count, 2)
        self.assertEqual(tasks.get(self.root, retry)["status"], "succeeded")
        with closing(store.connect(self.root)) as db:
            self.assertEqual(len(store.worlds(db)), 2)
