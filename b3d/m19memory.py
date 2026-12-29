"""M19 帳本查詢。每對啟動四個獨立程序，分別評估單世界和雙世界。"""
import math
from pathlib import Path
import subprocess
import time

from . import B3DError, m19bench
from .m19state import digest

VERSION = "memory.stats.1"
WARMUP, TICKS = 96, 480


def _mix(h, *fields):
    for field in fields:
        h = ((h ^ field) * 1099511628211) & ((1 << 64) - 1)
    return h


def _holder(h, allocation, kind, owner, size, references):
    return _mix(h, allocation, kind, len(owner), *owner.encode("ascii"), size, references)


def oracle(seed):
    """按物理預留計總額，兩次相同借閱只增加一筆持有者。"""
    by_kind = [0] * 6
    count = 1536 + seed % 256
    borrowed = aliases = 0
    prefix = 14695981039346656037
    for i in range(count):
        key = seed + i
        size = (key % 64 + 1) * 64
        owner = ("w" if key % 8 else "world/asset/stream/") + str(key)
        page = key % 16 == 1
        kind = 2 if page else key % 5
        by_kind[kind] += size
        prefix = _holder(prefix, i + 1, kind, owner, size, 1)
        if page:
            borrowed += size
            aliases += 1
            prefix = _holder(prefix, i + 1, 5, "snapshot", size, 2)
    expected = []
    peak = 0
    for tick in range(TICKS):
        size = 32 + tick % 128
        totals = by_kind.copy()
        totals[3] += size
        used = sum(totals)
        peak = max(peak, used)
        h = _holder(prefix, count + tick + 1, 3, "scratch", size, 1)
        expected.append(_mix(h, count + aliases + 1, 16 << 20, used, peak, *totals,
                             borrowed, borrowed, 0, 0, 0, 0))
    return expected


def _decode(output, expected, launched, elapsed):
    rows = output.splitlines()
    if len(rows) != 1 + (TICKS + 1) * len(expected):
        raise ValueError("incomplete_output")
    lines = iter(rows)
    launch, peak = map(int, next(lines).split())
    startup = launch - launched
    if not 0 < startup <= elapsed or peak < 0:
        raise ValueError("invalid_clock_or_peak")
    worlds, steady, errors = [], [], []
    for w, reference in enumerate(expected):
        start, end = map(int, next(lines).split())
        durations, observations = [], []
        for t, want in enumerate(reference):
            ns, value = map(int, next(lines).split())
            if ns <= 0:
                raise ValueError("invalid_duration")
            durations.append(ns)
            observations.append(value)
            if value != want:
                errors.append(dict(world=w, tick=t, expected=want, actual=value))
        if not 0 < start < end <= elapsed or sum(durations[WARMUP:]) > end - start:
            raise ValueError("invalid_steady_window")
        worlds.append(dict(start_ns=start, end_ns=end, durations_ns=durations, values=observations))
        steady.extend(durations[WARMUP:])
    start = min(w["start_ns"] for w in worlds)
    end = max(w["end_ns"] for w in worlds)
    overlap = min(w["end_ns"] for w in worlds) - max(w["start_ns"] for w in worlds)
    steady.sort()
    return dict(worlds=worlds, errors=errors, startup_ns=startup, elapsed_ns=elapsed,
                output_digest=digest(output.decode("ascii")), peak_bytes=peak,
                steady_ns=end-start, overlap_ns=overlap,
                steady_throughput=len(steady)*1e9/(end-start), samples=len(steady),
                p50_ns=steady[math.ceil(.50*len(steady))-1],
                p95_ns=steady[math.ceil(.95*len(steady))-1] if overlap > 0 else None,
                p99_ns=steady[math.ceil(.99*len(steady))-1], max_ns=steady[-1])


def _measure(binary, payload, expected, timeout):
    binary = Path(binary).resolve()
    start = time.perf_counter_ns()
    launched = time.time_ns()
    try:
        p = subprocess.run([binary], cwd=binary.parent, input=payload.encode("ascii"),
                           capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return dict(reason="timeout")
    except OSError as e:
        return dict(reason="launch_failed", errno=e.errno)
    elapsed = time.perf_counter_ns() - start
    if p.returncode:
        return dict(reason="process_failed", exit=p.returncode, elapsed_ns=elapsed,
                    stderr=p.stderr[-2048:].decode(errors="replace"))
    try:
        return _decode(p.stdout, expected, launched, elapsed)
    except ValueError as e:
        return dict(reason="invalid_measurement", detail=str(e)[:256],
                    output=p.stdout[:2048].decode(errors="replace"))


def paired(a, b, plan, stop):
    budget = plan["budget"]
    count = plan["gates"].get("pairs", 10)
    if type(count) is not int or not 1 <= count <= 100:
        raise B3DError("INVALID_ARGUMENT", "pairs 必須在 1 到 100。")
    raw = dict(suite=VERSION, wanted=count, warmup=WARMUP, ticks=TICKS, cases=0,
               single=dict(concurrency=1, pairs=[]), dual=dict(concurrency=2, pairs=[]),
               cache="fresh_process_os_cache_uncontrolled",
               throughput="queries_per_wall_second_including_scratch_and_observation")
    rounds = min(count, budget.get("max_cases", 4*count)//4)
    if min(budget.get("max_instances", 2), budget.get("cpu_slots", 2)) < 2:
        rounds, raw["reason"] = 0, "concurrency_budget"
    elif budget.get("max_ticks_per_case", TICKS) < TICKS:
        rounds, raw["reason"] = 0, "tick_budget"
    elif rounds < count:
        raw["reason"] = "case_budget"
    for i in range(rounds):
        seed = 1910000 + 37*i
        expected = [oracle(seed), oracle(seed+10007)]
        for key, n in (("single", 1), ("dual", 2)):
            row = dict(seed=seed, stdin=f"{seed} {n} {WARMUP} {TICKS}\n",
                       expected=expected[:n], order=["baseline", "candidate"][::1 if i%2 == 0 else -1])
            for name in row["order"]:
                exe = (a if name == "baseline" else b)["memory_probe"]
                result = row[name] = _measure(exe, row["stdin"], expected[:n], stop())
                raw["cases"] += 1
                if "reason" in result:
                    raw["interrupted"] = dict(scenario=key, side=name, pair=row)
                    break
            if "interrupted" in raw:
                break
            raw[key]["pairs"].append(row)
        if "interrupted" in raw:
            break
    gates = dict(version=VERSION, verdict="pass")
    for key in ("single", "dual"):
        s = gates[key] = m19bench.summarize(raw[key])
        s["version"] = VERSION
        s["wrong_observations"] = s.pop("wrong_hits")
        if s["pairs"] < count and s["verdict"] == "pass":
            s["verdict"] = "inconclusive"
        if s["verdict"] == "fail" or gates["verdict"] == "pass":
            gates["verdict"] = s["verdict"]
    if "interrupted" in raw:
        side = raw["interrupted"]["side"]
        pair = raw["interrupted"]["pair"]
        gates["reason"] = pair[side]["reason"]
        if gates["reason"] == "process_failed" or any(pair.get(k, {}).get("errors") for k in pair["order"]):
            gates["verdict"] = "fail"
    elif "reason" in raw:
        gates["reason"] = raw["reason"]
    return raw, gates
