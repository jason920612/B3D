"""核對兩個 volume3d 驗收目錄的逐步原始狀態、事件、摘要及分位耗時。"""
import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path

COUNTS = {"static": 600, "translation": 600, "supply": 60, "gate": 900,
          "immersed": 60, "wall": 1, "roof": 1}


def require(ok, label):
    if not ok:
        raise ValueError(label)


def report(folder, platform):
    data = (folder / "report.json").read_bytes()
    row = json.loads(data)
    require(not row["failures"] and row["platform"].startswith(platform), platform)
    a05 = row["cpu"]["M17-A05-volume3d"]
    for key, deficit in (("piston", .002), ("opposed_isolated_pistons", .001)):
        failure = a05[key]
        require(failure["rolled_back"] and failure["code"] == "EXECUTION_FAILED"
                and abs(failure["deficit_m3"] - deficit) < 1e-12, key)
    traces = {test["trace"]: test for area in row["cpu"].values()
              for test in area.values() if "trace" in test}
    require(set(traces) == {name + ".jsonl.gz" for name in COUNTS}, "trace set")
    return traces, {"report_sha256": hashlib.sha256(data).hexdigest(), "host_sha256": row["version"]}


def durations(times):
    ordered = sorted(times)
    return {str(p): ordered[math.ceil(len(ordered) * p / 100) - 1] for p in (50, 95, 99, 100)}


def compare(windows, linux):
    win, wmeta = report(windows, "Windows")
    lin, lmeta = report(linux, "Linux")
    result = {"windows": wmeta, "linux": lmeta, "matching_ticks": 0, "cases": {}}
    for name, count in COUNTS.items():
        path = name + ".jsonl.gz"
        require(win[path]["ticks"] == lin[path]["ticks"] == count, path)
        costs = [[], []]
        chain = hashlib.sha256()
        with gzip.open(windows / "cpu" / path) as wf, gzip.open(linux / "cpu" / path) as lf:
            for tick, pair in enumerate(zip(wf, lf, strict=True), 1):
                w, l = map(json.loads, pair)
                require(w["tick"] == l["tick"] == tick, (name, tick))
                for key in ("digest", "events", "systems"):
                    require(w[key] == l[key], (name, tick, key))
                chain.update(bytes.fromhex(w["digest"]))
                for values, row in zip(costs, (w, l)):
                    elapsed = row["duration_us"]["tank"]
                    require(math.isfinite(elapsed) and elapsed >= 0, (name, tick, "cost"))
                    values.append(elapsed)
        require(len(costs[0]) == count and
                win[path]["final"]["digest"] == lin[path]["final"]["digest"] == w["digest"], path)
        result["matching_ticks"] += count
        result["cases"][name] = {"ticks": count, "digest_chain_sha256": chain.hexdigest(),
                                 "windows_us": durations(costs[0]), "linux_us": durations(costs[1])}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("windows", type=Path)
    parser.add_argument("linux", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    verified = compare(args.windows, args.linux)
    with args.out.open("x", encoding="utf8", newline="\n") as output:
        print(json.dumps(verified, indent=2), file=output)
    print(verified["matching_ticks"], "ticks verified")
