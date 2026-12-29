"""合成四步資料驗證離線工具，不啟動遊戲或產生正式驗收資料。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import m14_timing_report as report


class CityTiming(unittest.TestCase):
    def test_misses(self):
        b = report.BUDGET
        rows = [dict(wait_ns=w, work_ns=t, elapsed_ns=w+t)
                for w, t in [(b+1, 1), (1, b+1), (0, b), (b+1, b+1), (b, 1)]]
        result = report.timing(rows)
        self.assertEqual(result["misses"], dict(wait_only=1, work_only=1, both_over=1, cumulative=1))
        self.assertEqual(result["elapsed"]["max_streak"], 2)
        self.assertEqual(report.stats([0]*7128+[b+1]*72)["p99_ms"], 0)

    def write_run(self, folder):
        host = dict(scope="city", workload="M14-A06", paced=True, warm_ticks=1, measured_ticks=3,
                    rounds=3, graphics_requested=False, cpu=[], ram_bytes=1,
                    files=[dict(Path="m14_city_test.exe", Hash="a"*64)])
        (folder/"host.json").write_text(json.dumps(host), encoding="utf-8-sig")
        summary = []
        for i, (worlds, r) in enumerate(report.ROUNDS):
            prefix = folder / f"city-{worlds}-{r}"
            for suffix in ("before.json", "after.json"):
                prefix.with_suffix("."+suffix).write_text('[{"Name":"fixture"}]')
            prefix.with_suffix(".stderr.txt").write_bytes(b"")
            csv = [",".join(report.COLUMNS)]
            for tick in range(1, 5):
                start = (tick-1)*1_000_000_000//60
                work = 20_000_000 if tick == 4 else 1_000_000
                row = dict(tick=tick, warm=int(tick == 1), scheduled_ns=start, begin_ns=start,
                           end_ns=start+work, work_ns=work, elapsed_ns=work, working_set_bytes=1,
                           moves=1000*worlds)
                for tier, p, n in zip(report.TIERS, report.PERIODS, report.POPULATION):
                    count = worlds*n if (tick-1) % p == 0 else 0
                    row[tier+"_updated"] = count
                    if tier != "far":
                        row[tier+"_routes"] = count
                csv.append(",".join(str(row.get(k, 0)) for k in report.COLUMNS))
            prefix.with_suffix(".csv").write_text("\n".join(csv))
            states = [dict(target=f"city-{j}", instance_id=f"city-{j}", population=report.POPULATION,
                           tick=4, moves=4000, updated=[200, 900, 9000], routes=[200, 900, 0],
                           rewards=1, beacon=True, far_progress_m=1, deferred=[1, 0, 0],
                           actor_digest="b"*64, events_digest="c"*64) for j in range(worlds)]
            result = dict(case="M14-A06", scope="city", worlds=worlds, worker_threads=6, warm_ticks=1,
                          paced=True, population_per_world=report.POPULATION, graphics_device_count=0,
                          first_work_ns=1000000, peak_sampled_bytes=1, threshold_met=False,
                          samples=3, max_ms=20, p50_ms=1, p95_ms=20, p99_ms=20, max_streak=1,
                          over_budget=1, work_p95_ms=20, work_p99_ms=20, wait_p95_ms=0, wait_p99_ms=0,
                          tier_ns=[0]*3, starved=[0]*3, deferred=[0]*3, updates=[100*worlds, 0, 0],
                          wait_backend="steady_clock.sleep_until", reduced_quota=states,
                          compiled_modules=["assets", "npc", "physics", "play"])
            prefix.with_suffix(".stdout.json").write_text(json.dumps(result))
            summary.append(json.dumps(dict(worlds=worlds, round=r, valid=True, exit_code=0, result=result,
                                           begin_utc=f"2026-01-01T00:0{i}:00Z", end_utc=f"2026-01-01T00:0{i}:10Z")))
        (folder/"summary.jsonl").write_text("\n".join(summary), encoding="utf-16")

    @patch.object(report, "WARM", 1)
    @patch.object(report, "SAMPLES", 3)
    def test_rounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.write_run(folder)
            result = report.assess(folder)
            self.assertFalse(result["all_rounds_within_p99"])
            self.assertEqual(result["over_budget"], 6)
            self.assertEqual(len(result["sha256"]), 32)
            csv = folder/"city-4-3.csv"
            original = csv.read_text()
            csv.write_text(original.replace("20000000", "19999999"))
            with self.assertRaisesRegex(ValueError, "timing"):
                report.assess(folder)
            csv.write_text(original.rsplit("\n", 1)[0])
            with self.assertRaisesRegex(ValueError, "incomplete"):
                report.assess(folder)
            csv.write_text(original)
            stdout = folder/"city-4-3.stdout.json"
            stdout.write_text("{}")
            with self.assertRaisesRegex(ValueError, "stdout"):
                report.assess(folder)
