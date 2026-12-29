"""離線核對 check_m14_city.ps1 -Paced 的原始時序與六輪摘要。"""
import argparse
import csv
import hashlib
import io
import json
from collections import Counter
from datetime import datetime
from itertools import groupby
from pathlib import Path, PureWindowsPath
import re


WARM = 1800
SAMPLES = 7200
BUDGET = 16_670_000
TIERS = ("near", "mid", "far")
PERIODS = (3, 12, 60)
POPULATION = [100, 900, 9000]
ROUNDS = [(n, r) for n in (1, 4) for r in (1, 2, 3)]
COLUMNS = ("tick warm scheduled_ns begin_ns end_ns elapsed_ns wait_ns work_ns working_set_bytes "
           "quest_ns lod_ns quest_cycles lod_cycles near_actor_cycles mid_actor_cycles moves "
           "quest_events planning_ns steering_ns motion_ns").split() + [
    f"{tier}_{field}" for tier in TIERS
    for field in ("ns", "lod_cycles", "updated", "routes", "deferred", "starved", "max_wait_ticks")
]


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode(data):
    return data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")


def stats(values):
    sorted_ns = sorted(values)
    n = len(values)
    check(n > 0, "empty series")
    result = {f"p{p}_ms": sorted_ns[(p*n + 99)//100 - 1]/1e6 for p in (50, 95, 99)}
    late = [v > BUDGET for v in values]
    return dict(result, samples=n, max_ms=sorted_ns[-1]/1e6, over_budget=sum(late),
                max_streak=max((sum(group) for key, group in groupby(late) if key), default=0))


def timing(rows):
    metrics = {k: stats([r[k + "_ns"] for r in rows]) for k in ("elapsed", "work", "wait")}
    misses = Counter(wait_only=0, work_only=0, both_over=0, cumulative=0)
    for r in rows:
        if r["elapsed_ns"] > BUDGET:
            w, t = r["wait_ns"] > BUDGET, r["work_ns"] > BUDGET
            misses["both_over" if w and t else "wait_only" if w else "work_only" if t else "cumulative"] += 1
    check(sum(misses.values()) == metrics["elapsed"]["over_budget"], "miss accounting")
    return dict(metrics, misses=dict(misses))


def read_samples(data, worlds):
    reader = csv.reader(io.StringIO(decode(data), newline=""), strict=True)
    check(next(reader, None) == COLUMNS, "unexpected CSV columns")
    rows = []
    previous = 0
    for tick, cells in enumerate(reader, 1):
        check(len(cells) == len(COLUMNS) and all(s.isascii() and s.isdecimal() for s in cells),
              f"invalid row at tick {tick}")
        r = dict(zip(COLUMNS, map(int, cells)))
        check(r["tick"] == tick and r["warm"] == int(tick <= WARM), f"tick or phase gap at {tick}")
        scheduled = (tick - 1)*1_000_000_000//60
        begin, end = r["begin_ns"], r["end_ns"]
        check(r["scheduled_ns"] == scheduled and begin >= previous and end > begin and
              r["wait_ns"] == begin-scheduled and r["work_ns"] == end-begin and
              r["elapsed_ns"] == end-scheduled, f"invalid timing at tick {tick}")
        previous = end
        check(r["moves"] == 1000*worlds and r["working_set_bytes"] > 0,
              f"missing movement or memory at tick {tick}")
        for tier, period, population in zip(TIERS, PERIODS, POPULATION):
            due = 0 if (tick-1) % period else population*worlds
            check(r[tier+"_updated"] == due and r[tier+"_routes"] == (0 if tier == "far" else due),
                  f"{tier} workload mismatch at tick {tick}")
        rows.append(r)
    check(len(rows) == WARM+SAMPLES, f"incomplete CSV: {len(rows)} rows")
    return rows


def summarize(data, worlds, result):
    all_rows = read_samples(data, worlds)
    rows = all_rows[WARM:]
    report = timing(rows)
    elapsed = report["elapsed"]
    expected = dict(case="M14-A06", scope="city", worlds=worlds, worker_threads=6,
                    warm_ticks=WARM, paced=True, population_per_world=POPULATION,
                    graphics_device_count=0, first_work_ns=all_rows[0]["work_ns"],
                    peak_sampled_bytes=max(r["working_set_bytes"] for r in rows),
                    threshold_met=elapsed["p99_ms"] <= BUDGET/1e6, **elapsed)
    for field in ("work", "wait"):
        for p in ("p95_ms", "p99_ms"):
            expected[field+"_"+p] = report[field][p]
    for field, key in (("ns", "tier_ns"), ("updated", "updates"), ("deferred", "deferred"), ("starved", "starved")):
        expected[key] = [sum(r[t+"_"+field] for r in rows) for t in TIERS]
    for key, value in expected.items():
        check(result[key] == value, f"{key} mismatch: raw={value} declared={result[key]}")
    check(result["wait_backend"] in ("win32.high_resolution_timer", "steady_clock.sleep_until"),
          "unexpected wait backend")
    check(set(result["compiled_modules"]) == {"assets", "npc", "physics", "play"}, "compiled modules")
    check(len(result["reduced_quota"]) == worlds, "world count after quota change")
    for i, city in enumerate(result["reduced_quota"]):
        check(city["target"] == city["instance_id"] == f"city-{i}" and city["population"] == POPULATION,
              f"city-{i} identity or population")
        total = WARM+SAMPLES
        updates = [(total+p-1)//p*n for n, p in zip(POPULATION, PERIODS)]
        check(city["tick"] == total and city["moves"] == total*1000 and city["updated"] == updates
              and city["routes"] == [*updates[:2], 0], f"city-{i} counters")
        check(city["rewards"] == 1 and city["beacon"] is True and city["far_progress_m"] > 0
              and city["deferred"][0] >= 1, f"city-{i} quest, route or quota")
        for key in ("actor_digest", "events_digest"):
            check(re.fullmatch(r"[0-9a-fA-F]{64}", city[key]), f"invalid {key}")
    groups = {"far_due": [], "mid_due": [], "near_due": [], "movement_only": []}
    for r in rows:
        name = next((tier+"_due" for tier in reversed(TIERS) if r[tier+"_updated"]), "movement_only")
        groups[name].append(r)
    report.update({k: expected[k] for k in ("threshold_met", "peak_sampled_bytes", "tier_ns",
                                             "updates", "deferred", "starved")})
    report.update(wait_backend=result["wait_backend"], warmup=timing(all_rows[:WARM]),
                  by_heaviest_due_tier={k: timing(v) for k, v in groups.items() if v},
                  moves=sum(r["moves"] for r in rows), quest_events=sum(r["quest_events"] for r in rows),
                  max_wait_ticks=[max(r[t+"_max_wait_ticks"] for r in rows) for t in TIERS],
                  tier_cycles=[sum(r[t+"_lod_cycles"] + r.get(t+"_actor_cycles", 0) for r in rows) for t in TIERS],
                  phase_ms={k: stats([r[k+"_ns"] for r in rows]) for k in ("planning", "steering", "motion")},
                  worst_tick=max(rows, key=lambda r: r["elapsed_ns"])["tick"])
    return report


def assess(directory, exe=None):
    evidence = {}

    def read(name):
        data = (directory / name).read_bytes()
        evidence[name] = digest(data)
        return data

    host = json.loads(decode(read("host.json")))
    check(host["scope"] == "city" and host["workload"] == "M14-A06" and host["paced"] is True and
          host["warm_ticks"] == WARM and host["measured_ticks"] == SAMPLES and host["rounds"] == 3
          and host["graphics_requested"] is False, "requires check_m14_city.ps1 -Paced")
    recorded = [f["Hash"].lower() for f in host["files"]
                if PureWindowsPath(f["Path"]).name.lower() == "m14_city_test.exe"]
    check(len(recorded) == 1 and re.fullmatch("[0-9a-f]{64}", recorded[0]), "missing executable SHA-256")
    if exe is not None:
        check(digest(exe.read_bytes()) == recorded[0], "executable hash mismatch")
    entries = [json.loads(line) for line in decode(read("summary.jsonl")).splitlines()]
    check([(e["worlds"], e["round"]) for e in entries] == ROUNDS, "expected six ordered independent rounds")
    check({p.name for p in directory.glob("city-*.csv")} == {f"city-{n}-{r}.csv" for n, r in ROUNDS},
          "unexpected round CSV set")
    reports = []
    replay = {}
    end = None
    for entry in entries:
        n, r = entry["worlds"], entry["round"]
        prefix = f"city-{n}-{r}"
        check(entry["valid"] is True and entry["exit_code"] == 0, f"{prefix}: invalid process")
        begin = datetime.fromisoformat(entry["begin_utc"].replace("Z", "+00:00"))
        check(end is None or begin >= end, f"{prefix}: overlapping run")
        end = datetime.fromisoformat(entry["end_utc"].replace("Z", "+00:00"))
        check(end > begin, f"{prefix}: invalid wall clock")
        for suffix in ("before.json", "after.json"):
            check(json.loads(decode(read(prefix+"."+suffix))), f"{prefix}: missing process snapshot")
        check(not decode(read(prefix+".stderr.txt")).strip(), f"{prefix}: stderr not empty")
        result = json.loads(decode(read(prefix+".stdout.json")))
        check(entry["result"] == result, f"{prefix}: stdout differs from summary")
        try:
            row = summarize(read(prefix+".csv"), n, result)
        except (KeyError, ValueError) as e:
            raise ValueError(f"{prefix}: {e}") from e
        if "tick_boost" in host or "tick_priority" in result:
            enabled = host["tick_boost"]
            changes = 6 * (WARM + SAMPLES) if enabled else 0
            expected = dict(enabled=enabled, raised=changes, restored=changes, skipped=0, failed=0)
            check(type(enabled) is bool and result["tick_priority"] == expected, f"{prefix}: priorities")
            row["tick_priority"] = expected
        for city in result["reduced_quota"]:
            check(replay.setdefault(city["instance_id"], city) == city, f"{prefix}: replay differs")
        reports.append(dict(worlds=n, round=r, **row))
    return dict(case="M14-A06", evidence_valid=True, hardware_qualification="not_evaluated",
                cpu=host["cpu"], ram_bytes=host["ram_bytes"], budget_ns=BUDGET,
                executable_sha256=recorded[0], executable_verified=exe is not None,
                all_rounds_within_p99=all(row["threshold_met"] for row in reports),
                measured_samples=len(reports)*SAMPLES,
                over_budget=sum(row["elapsed"]["over_budget"] for row in reports),
                rounds=reports, final_states=replay, sha256=evidence,
                evidence_sha256=digest(json.dumps(evidence, sort_keys=True, separators=(",", ":")).encode()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="六輪輸出資料夾")
    parser.add_argument("--exe", type=Path, help="另核對建置執行檔 SHA-256")
    parser.add_argument("--output", type=Path, help="寫入新的 JSON 檔案，省略時輸出至終端")
    args = parser.parse_args()
    try:
        result = assess(args.run, args.exe)
        text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(text+"\n")
            for row in result["rounds"]:
                e = row["elapsed"]
                print(f'{row["worlds"]}/{row["round"]} p99={e["p99_ms"]} ms '
                      f'late={e["over_budget"]} max_streak={e["max_streak"]} threshold_met={row["threshold_met"]}')
            print("evidence_sha256", result["evidence_sha256"])
            print("report_sha256", digest(args.output.read_bytes()))
        else:
            print(text)
    except (KeyError, ValueError, TypeError, OSError, csv.Error, IndexError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
