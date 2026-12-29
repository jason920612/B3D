"""驗證引擎作業邊界。以 B3D_TEST_BLENDER=1 附加獨立背景工作程序實機驗證。"""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from b3d import B3DError, forge_jobs as jobs, store


class ForgeJobsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        store.init(self.root, "jobs")
        self.provider = Mock()
        self.provider.freeze.side_effect = lambda root, req: {
            **req, "_snapshot": {"name": req["parameters"]["name"], "source_digest": "rev-1"}}
        self.provider.dispatch.return_value = {"build_id": "candidate"}

    def call(self, op, opts=None, **params):
        return jobs.dispatch(self.root, {"operation": op, "parameters": params, "options": opts or {}})

    def submit(self, name="studio", **extra):
        return self.call("engine.build", {"async": True, **extra}, name=name)

    def check_error(self, code, fn, *args, **kwargs):
        with self.assertRaises(B3DError) as caught:
            fn(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    @patch.object(jobs, "_launch")
    def test_queue_and_replay(self, launch):
        with patch.object(jobs, "_provider", return_value=self.provider):
            original = self.submit(idempotency_key="one")
            self.check_error("REVISION_CONFLICT", self.submit, "STUDIO")
            self.check_error("IDEMPOTENCY_CONFLICT", self.submit, "other", idempotency_key="one")
            jobs.run(self.root, original["task_id"])
            self.provider.freeze.reset_mock()
            replay = self.submit(idempotency_key="one")
            self.assertEqual(replay["task_id"], original["task_id"])
            self.assertEqual(replay["status"], "succeeded")
            self.assertEqual(replay["build_id"], "candidate")
            self.assertEqual(replay["result"], {"build_id": "candidate"})
            self.assertEqual(replay["locked_source_digest"], "rev-1")
            self.provider.freeze.assert_not_called()
            launch.assert_called_once()

    @patch.object(jobs, "_launch")
    def test_retry_and_stable_cursor(self, launch):
        with patch.object(jobs, "_provider", return_value=self.provider):
            task = self.submit()
            self.assertEqual("cancelled", self.call("task.cancel", task_id=task["task_id"])["status"])
            jobs.run(self.root, task["task_id"])
            self.provider.dispatch.assert_not_called()
            retry = self.call("task.retry", task_id=task["task_id"])
            self.assertNotEqual(task["task_id"], retry["task_id"])
            self.assertEqual(retry["retry_of"], task["task_id"])
            self.assertEqual(retry["input_digest"], task["input_digest"])
            self.provider.freeze.assert_called_once()
            page = self.call("engine.jobs", {"limit": 1})
            self.submit("newer")
            tail = self.call("engine.jobs", {"limit": 1, "cursor": page["next_cursor"]})
            self.assertEqual(tail["items"][0]["task_id"], task["task_id"])
            self.assertIsNone(tail["next_cursor"])

    @patch.object(jobs, "_launch")
    def test_cancel_publication_fence(self, launch):
        def early(root, req):
            self.call("task.cancel", task_id=req["task_id"])
            self.assertTrue(jobs.is_cancelled(root, req))
            jobs.before_publish(root, req)
            raise AssertionError("不應進入發布")

        def late(root, req):
            jobs.before_publish(root, req)
            self.check_error("REVISION_CONFLICT", self.call, "task.cancel", task_id=req["task_id"])
            return {"build_id": "candidate"}

        with patch.object(jobs, "_provider", return_value=self.provider):
            for action, expected in ((early, "cancelled"), (late, "succeeded")):
                self.provider.dispatch.side_effect = action
                task_id = self.submit()["task_id"]
                with patch.object(jobs.traceback, "print_exc"):
                    jobs.run(self.root, task_id)
                self.assertEqual(self.call("task.get", task_id=task_id)["status"], expected)

    @patch.object(jobs, "_launch")
    def test_worker_loss_and_launch_error(self, launch):
        with patch.object(jobs, "_provider", return_value=self.provider):
            task_id = self.submit()["task_id"]
            with closing(store.connect(self.root)) as db:
                db.execute("UPDATE forge_jobs SET lease=0 WHERE task_id=?", (task_id,))
            item = self.call("task.get", task_id=task_id)
            self.assertEqual(item["error"]["code"], "WORKER_LOST")
            jobs.run(self.root, task_id)
            self.provider.dispatch.assert_not_called()
            launch.side_effect = OSError("launch")
            self.check_error("WORKER_LOST", self.call, "engine.build", name="studio")

    @unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
    def test_real_blender_detached_worker(self):
        launch = jobs._launch
        def start(*args):
            reaper = launch(*args)
            self.addCleanup(reaper.join, 15)
            return reaper

        with patch.object(jobs, "_launch", side_effect=start):
            task = self.call("engine.test", {"async": True}, build_id="official", suite="smoke")
        deadline = time.monotonic() + 120
        while task["status"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(.25)
            task = self.call("task.get", task_id=task["task_id"])
        self.assertEqual(task["status"], "succeeded", task)
        self.assertEqual([task["result"]["build_id"]], task["locked_build_ids"])
        self.assertTrue(task["result"]["passed"])
        log = Path(task["worker_log"])
        self.assertIn("succeeded", log.read_text(encoding="utf-8"))
        # 在等待程序退出前立即搬移日誌。Windows 若仍有寫入者就會拒絕。
        log.rename(log.with_suffix(".done"))
