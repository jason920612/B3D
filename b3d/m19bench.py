"""固定查詢資料與獨立正確性裁判。程序成對取樣，禁止逐查詢重抽樣。"""
import math
from pathlib import Path
import random
import statistics
import subprocess
import time

from . import B3DError
from .m19state import digest

VERSION = "sweep.1"
WARMUP = 96


def samples(seed, n):
    rng = random.Random(seed)
    rows = [(1., 300., 0., 1), (1., 0., -3., 1), (1., 300., 0., 0), (2., 0., 0., 1),
            (2.125, -2., 1., 1), (8191., -7., 0., 1), (-10., 1., 1., 1)]
    while len(rows) < n:
        rows.append((rng.randrange(-100, 66000)/8, rng.randrange(-4000, 4001)/8,
                     rng.randrange(-256, 257)/8, int(rng.random() > .1)))
    return rows[:n]


def oracle(x, dx, v, loaded):
    if not loaded:
        return -1
    speed = dx-v
    i = math.floor(x/2)
    if 0 <= i < 4096 and x <= 2*i+.125:
        return 0
    if speed > 0:
        entry = max(i+1, 0)*2
        if entry <= 8190 and entry <= x+speed:
            return (entry-x)/speed
    if speed < 0:
        entry = min(i, 4095)*2+.125
        if entry >= .125 and entry >= x+speed:
            return (entry-x)/speed
    return -1


def measure(binary, rows, timeout):
    payload = "".join(" ".join(map(str, r))+"\n" for r in rows).encode()
    start = time.perf_counter()
    try:
        p = subprocess.run([binary], cwd=Path(binary).parent, input=payload, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise B3DError("BUDGET_EXCEEDED", "查詢超過時間上限。") from e
    elapsed = time.perf_counter()-start
    lines = p.stdout.splitlines()
    if p.returncode or len(lines) != len(rows)+1:
        raise B3DError("EXECUTION_FAILED", "查詢程序沒有完整輸出。", {"exit": p.returncode})
    values, durations, errors = [], [], []
    try:
        for i, (row, line) in enumerate(zip(rows, lines)):
            hit, ns = line.split()
            hit, ns = float(hit), int(ns)
            if not math.isfinite(hit) or ns < 0:
                raise ValueError()
            values.append(hit)
            durations.append(ns)
            expected = oracle(*row)
            if abs(expected-hit) > 1e-12:
                errors.append(dict(index=i, input=row, expected=expected, actual=hit))
        memory = int(lines[-1])
    except ValueError as e:
        raise B3DError("EXECUTION_FAILED", "不合法的碰撞輸出。") from e
    steady = sorted(durations[WARMUP:])
    return {"seconds_including_start": elapsed, "peak_bytes": memory,
            "p95_ns": steady[math.ceil(.95*len(steady))-1] if steady else None,
            "steady_throughput": len(steady)*1e9/sum(steady) if sum(steady) else None,
            "durations_ns": durations, "values": values, "errors": errors,
            "output_digest": digest(p.stdout.decode("ascii"))}


def single(case):
    n = min(case["budget"]["max_ticks_per_case"], 1000)
    rows = samples(case["seed"], n)
    result = measure(case["executable"], rows, case["budget"]["max_wall_seconds"])
    verdict = "fail" if result["errors"] else ("pass" if n > WARMUP else "inconclusive")
    return {"verdict": verdict, "reason": "wrong_hit" if result["errors"] else verdict, "ticks": n,
            "events": ["thin_wall", "moving", "unloaded"][:n], "inputs": rows,
            "observations": result["values"], "measurement": result}


def summarize(raw):
    pairs = raw["pairs"]
    misses = sum(len(x[k]["errors"]) for x in pairs for k in ("baseline", "candidate"))
    enough = len(pairs) >= 10 and all(p["baseline"]["p95_ns"] and p["candidate"]["p95_ns"]
                                      and p["baseline"]["peak_bytes"] and p["candidate"]["peak_bytes"]
                                      for p in pairs)
    out = {"version": VERSION, "wrong_hits": misses, "pairs": len(pairs), "seed": 1906,
           "resamples": 10000, "max_p95_ratio": .95, "max_peak_ratio": 1.05,
           "verdict": "fail" if misses else "inconclusive"}
    if enough:
        ratios = [p["candidate"]["p95_ns"]/p["baseline"]["p95_ns"] for p in pairs]
        peak = [p["candidate"]["peak_bytes"]/p["baseline"]["peak_bytes"] for p in pairs]
        rng = random.Random(out["seed"])
        draws = sorted(statistics.median(rng.choices(ratios, k=len(pairs))) for _ in range(10000))
        lo, hi = draws[249], draws[9749]
        out.update(median=statistics.median(ratios), interval=[lo, hi], ratios=ratios, peak_ratios=peak)
        if misses or max(peak) > 1.05 or lo >= .95:
            out["verdict"] = "fail"
        elif hi < .95:
            out["verdict"] = "pass"
    return out


def paired(a, b, plan, stop):
    budget = plan["budget"]
    count = plan["gates"].get("pairs", 10)
    if type(count) is not int or not 1 <= count <= 100:
        raise B3DError("INVALID_ARGUMENT", "pairs 必須在 1 到 100。")
    n = min(1000, budget.get("max_ticks_per_case", 1000))
    pairs = []
    raw = dict(pairs=pairs, warmup=WARMUP, concurrency=1, suite=VERSION, wanted=count)
    for i in range(min(count, budget.get("max_cases", 2*count)//2)):
        seed = 1900000+i
        rows = samples(seed, n)
        row = {"seed": seed, "inputs": rows, "order": ["baseline", "candidate"][::1 if i%2 == 0 else -1]}
        for name in row["order"]:
            left = stop()
            exe = (a if name == "baseline" else b)["executable"]
            row[name] = measure(exe, rows, left)
        pairs.append(row)
    gates = summarize(raw)
    if len(pairs) != count and gates["verdict"] == "pass":
        gates["verdict"] = "inconclusive"
    return raw, gates
