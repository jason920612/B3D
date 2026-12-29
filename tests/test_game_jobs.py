"""M6 的非同步 CLI 與分支隔離。原生建置存在時另跑獨立程序。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from b3d import B3DError, game, game_jobs as jobs, store


class GameJobTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        store.init(self.root, "game")
        self.request = dict(protocol="1.0", request_id="one", operation="game.runtime.create",
                            parameters={"fixture": "counter"}, targets=["a", "b"],
                            options={"async": True, "idempotency_key": "same"})

    def job(self, task_id, command="get", branch="main", **opts):
        return jobs.dispatch(self.root, dict(operation="task." + command, branch=branch,
                                             parameters={"task_id": task_id}, options=opts))

    @patch.object(jobs, "_launch")
    def test_durable_idempotency_and_cancel_before_launch(self, launch):
        job = jobs.submit(self.root, self.request)
        key = job["task_id"]
        duplicate = jobs.submit(self.root, dict(self.request, request_id="other"))
        self.assertEqual(key, duplicate["task_id"])
        launch.assert_called_once()
        with self.assertRaises(B3DError) as exc:
            jobs.submit(self.root, dict(self.request, targets=["b"]))
        self.assertEqual(exc.exception.code, "IDEMPOTENCY_CONFLICT")
        with self.assertRaises(B3DError) as exc:
            self.job(key, branch="other")
        self.assertEqual(exc.exception.code, "NOT_FOUND")
        self.assertEqual(self.job(key, "cancel")["status"], "cancelled")
        with patch.object(game, "execute") as execute:
            jobs.run(self.root, "main", key)
            execute.assert_not_called()
        retry = self.job(key, "retry")
        self.assertEqual(retry["retry_of"], key)
        self.assertNotEqual(retry["task_id"], key)
        self.assertEqual(self.job(key, "retry")["task_id"], retry["task_id"])

    @patch.object(jobs, "_launch")
    def test_cancel_running_and_retry_unstarted_only(self, launch):
        key = jobs.submit(self.root, self.request)["task_id"]

        def running(root, request):
            self.assertNotIn("async", request["options"])
            self.assertEqual(request["request_id"], key)
            self.assertTrue(self.job(key, "cancel")["cancel_requested"])
            self.assertTrue((game.data_root(root, "main") / (key + ".cancel")).is_file())
            raise B3DError("PARTIAL", "部分完成", {"items": [
                {"target": "a", "tick": 0},
                {"target": "b", "error": {"code": "CANCELLED", "details": {"phase": "queued"}}}]})

        with patch.object(game, "execute", side_effect=running):
            jobs.run(self.root, "main", key)
        first = self.job(key, limit=1)
        second = self.job(key, cursor=first["next_cursor"])
        self.assertEqual(first["status"], "partial")
        self.assertEqual(first["items"][0]["target"], "a")
        self.assertEqual(second["items"][0]["target"], "b")
        retry = self.job(key, "retry")
        with patch.object(game, "execute", return_value={"items": [{"target": "b"}]}) as execute:
            jobs.run(self.root, "main", retry["task_id"])
        self.assertEqual(execute.call_args.args[1]["targets"], ["b"])
        self.assertEqual(self.job(retry["task_id"])["status"], "succeeded")

    @patch.object(jobs, "_launch")
    def test_lost_worker_and_partial_commit(self, launch):
        key = jobs.submit(self.root, self.request)["task_id"]
        with jobs._db(game.data_root(self.root, "main")) as db:
            db.execute("UPDATE jobs SET lease=0 WHERE task_id=?", (key,))
        self.assertEqual(self.job(key)["error"]["code"], "WORKER_LOST")
        key = self.job(key, "retry")["task_id"]
        error = B3DError("CANCELLED", "部分步已提交", {"items": [
            {"target": "a", "error": {"code": "CANCELLED", "details": {"committed": 3}}}]})
        with patch.object(game, "execute", side_effect=error):
            jobs.run(self.root, "main", key)
        self.assertEqual(self.job(key)["status"], "partial")
        with self.assertRaises(B3DError):
            self.job(key, "retry")

    @unittest.skipUnless(game.BINARY.is_file(), "尚未建置 M6 原生執行檔")
    def test_native_async_step(self):
        def wait(request):
            queued = game.dispatch(self.root, request)
            end = time.monotonic() + 30
            while time.monotonic() < end:
                done = self.job(queued["task_id"])
                if done["status"] not in {"queued", "running"}:
                    self.assertEqual(done["status"], "succeeded", done)
                    return done
                time.sleep(.1)
            self.fail("工作逾時")

        created = wait(self.request)
        step = dict(self.request, operation="game.runtime.step",
                    targets=[i["instance_id"] for i in created["items"]],
                    parameters={"expected_tick": 0, "ticks": 3},
                    options={"async": True, "idempotency_key": "steps"})
        stepped = wait(step)
        self.assertEqual([i["tick"] for i in stepped["items"]], [3, 3])
        self.assertEqual(game.dispatch(self.root, step)["task_id"], stepped["task_id"])
