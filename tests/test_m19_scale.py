"""試玩派送的故障注入。原生多程序驗收另見 scripts/m19_scale.py。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from b3d import B3DError, cli, game_jobs, m19trial as trial, store


class TrialScale(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name).resolve()
        store.init(self.root, "scale")
        self.d = trial.directory(self.root, {})

    def plan(self, seeds=(7, 11), **extra):
        budget = dict(max_instances=1, max_ticks_per_case=500, max_wall_seconds=60, page_size=1)
        budget.update(extra)
        params = dict(suite_id="lighthouse_layout_v1", policy_id="driver_rules_v1",
                      seeds=list(seeds), budget=budget)
        req = dict(protocol="1.0", operation="game.trial.plan", targets=["harbor"],
                   request_id="plan", parameters=params)
        cli.validate(req)
        with patch("b3d.game.runtime_binary", return_value=Path(__file__)):
            self.m = trial.plan(self.root, req)["items"][0]
        self.meter = "metrics_" + self.m["batch"]
        self.request = dict(protocol="1.0", operation="game.trial.run", parameters={},
                            request_id="first", targets=[self.m["trial_plan_id"]])

    def cases(self):
        req = dict(parameters={"fields": ["cases"]}, targets=[self.m["trial_id"]])
        return trial.inspect(self.root, req)["items"][0]["cases"]

    def test_large_plan_and_bounded_page(self):
        self.plan(range(10001))
        self.assertEqual(10001, self.m["estimate"]["cases"])
        self.assertEqual(50, len(self.cases()))
        self.assertFalse(any(self.d.glob("case_*.json")))

    def test_tiny_storage_keeps_no_payload(self):
        self.plan(storage_bytes=1)
        with patch.object(trial, "play", return_value={"verdict": "pass", "ticks": 5}) as play:
            for _ in range(2):
                result = trial.run(self.root, self.request)
                self.assertEqual(0, result["metrics"]["bytes"])
                self.assertEqual({"storage_budget": 2}, result["items"][0]["reasons"])
            play.assert_called_once()
        self.assertTrue(all("result" not in trial.load(self.d, p.stem) for p in self.d.glob("case_*.json")))

    def test_dispatcher_lost_at_deadline(self):
        self.plan()
        with patch.object(trial, "play", side_effect=RuntimeError("lost")):
            with self.assertRaises(RuntimeError):
                trial.run(self.root, self.request)
        metrics = trial.load(self.d, self.meter)
        metrics["deadline"] = time.time() - 1
        trial.save(self.d, self.meter, metrics)
        with patch.object(trial, "play") as play:
            result = trial.run(self.root, self.request)
            play.assert_not_called()
        self.assertEqual(metrics["deadline"], result["metrics"]["deadline"])
        self.assertEqual({"wall_budget": 2}, result["items"][0]["reasons"])
        self.assertEqual("worker_lost", self.cases()[0]["attempts"][0]["status"])

    def test_expired_job_cannot_publish(self):
        self.plan()

        def expire(root, request, case):
            with game_jobs._db(self.d.parent) as db:
                db.execute("UPDATE jobs SET lease=0 WHERE task_id=?", (request["request_id"],))
            return {"verdict": "pass", "ticks": 5}

        with patch.object(trial, "play", side_effect=expire) as play:
            with self.assertRaises(B3DError) as caught:
                game_jobs.submit(self.root, self.request, inline=True)
            play.assert_called_once()
        self.assertEqual("WORKER_LOST", caught.exception.code)
        first, second = self.cases()
        self.assertNotIn("result", first)
        self.assertNotIn("attempts", second)
        self.assertIsNone(first["active"])
        with patch.object(trial, "play", return_value={"verdict": "pass", "ticks": 6}):
            result = trial.run(self.root, dict(self.request, request_id="next"))
        self.assertEqual({"pass": 2}, result["items"][0]["counts"])
        self.assertEqual([1, 2], [a["generation"] for a in self.cases()[0]["attempts"]])

    def test_batch_snapshot_cannot_be_relaxed(self):
        self.plan()
        self.m["budget"]["max_instances"] += 1
        trial.save(self.d, self.m["trial_plan_id"], self.m)
        with self.assertRaises(B3DError) as caught:
            trial.run(self.root, self.request)
        self.assertEqual("PLAN_EXPIRED", caught.exception.code)
