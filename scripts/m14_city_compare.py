"""Compare A06 city replay and fixed-rate costs across two independent builds."""
import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def outputs(a, b):
    replay = a / "m14_city_replay.exe"
    if not replay.exists():
        replay = a / "city_replay_before.exe"
    return {"A": a / "m14_city_test.exe", "B": b / "m14_city_test.exe",
            "replay_A": replay, "replay_B": b / "m14_city_replay.exe"}


def environment(boost):
    env = os.environ.copy()
    env.pop("B3D_CITY_TICK_BOOST", None)
    if boost:
        env["B3D_CITY_TICK_BOOST"] = "1"
    return env


def replay(programs, target, boost=False):
    if boost:
        check(programs["A"] == programs["B"], "Use one binary to compare priority settings")
    target.mkdir(parents=True)
    evidence = {"executables": {name: digest(path) for name, path in programs.items()},
                "replays": {}, "checks": {}}
    for name in (() if boost else ("workers", "nav", "motion", "steer")):
        stem = ("city_" if name in ("workers", "nav") else "") + name
        exe = programs["B"].parent / f"m14_{stem}_test.exe"
        result = subprocess.run([exe], capture_output=True, check=True, timeout=180)
        evidence["checks"][name] = {"sha256": digest(exe), "output": result.stdout.decode()}
    modes = [("A", 6), ("B", 6)]
    if not boost:
        modes.append(("B", 1))
    for version, workers in modes:
        path = target / f"{version}-{workers}.jsonl"
        subprocess.run([programs["replay_" + version], str(workers), path], check=True, timeout=240,
                       env=environment(boost and version == "B"))
        rows = path.read_bytes().splitlines()
        check(len(rows) == 79, path.name)
        if version == "A":
            reference = rows
        for line, (left, right) in enumerate(zip(reference, rows), 1):
            check(left == right, f"{path.name} / {line}")
        evidence["replays"][path.name] = digest(path)
        print(path.name, digest(path), flush=True)
    (target / "equivalence.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")


def run(exe, prefix, worlds, warm, count, boost=None):
    output = prefix.with_suffix(".csv")
    with prefix.with_suffix(".json").open("xb") as log, prefix.with_suffix(".stderr").open("xb") as err:
        subprocess.run([exe, output, str(worlds), str(warm), str(count), "1"], stdout=log,
                       stderr=err, check=True, env=environment(boost), timeout=180 + (warm + count) // 10)
    data = json.loads(prefix.with_suffix(".json").read_bytes())
    if boost is not None:
        expected = 6 * (warm + count) if boost else 0
        check(data["tick_priority"] == dict(enabled=boost, raised=expected, restored=expected,
                                           skipped=0, failed=0), "priority mismatch")
    check(data["population_per_world"] == [100, 900, 9000] and data["worlds"] == worlds and
          data["worker_threads"] == 6 and data["paced"] and data["samples"] == count and
          data["warm_ticks"] == warm and not data["graphics_device_count"], prefix)
    fields = ["tick", "moves", "quest_events"] + [
        f"{tier}_{field}" for tier in ("near", "mid", "far")
        for field in ("updated", "routes", "deferred", "starved", "max_wait_ticks")]
    with output.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    check(len(rows) == warm + count, "incomplete sample")
    for t, row in enumerate(rows, 1):
        check(int(row["tick"]) == t and int(row["warm"]) == int(t <= warm) and
              int(row["moves"]) == 1000 * worlds and
              int(row["elapsed_ns"]) == int(row["work_ns"]) + int(row["wait_ns"]), (prefix, t))
    trace = [data["reduced_quota"], [[int(row[k]) for k in fields] for row in rows]]
    measured = rows[warm:]
    phases = {k: [int(row[k + "_ns"]) for row in measured]
              for k in ("elapsed", "work", "wait", "planning", "steering", "motion")}
    check(sum(ns > 16_670_000 for ns in phases["elapsed"]) == data["over_budget"], "late count")
    return trace, phases


def summarize(phases):
    n = len(phases["elapsed"])
    late = sum(ns > 16_670_000 for ns in phases["elapsed"])
    report = {"samples": n, "late": late, "late_pct": 100 * late / n}
    for name, ns in phases.items():
        times = sorted(ns)
        report[name + "_ms"] = {f"p{p}": times[(n * p + 99) // 100 - 1] / 1e6 for p in (50, 95, 99)}
    return report


def compare(programs, target, warm, count, boost=False):
    evidence = json.loads((target / "equivalence.json").read_bytes())
    for name, path in programs.items():
        check(digest(path) == evidence["executables"][name], name)
    for name in (("A-6.jsonl", "B-6.jsonl") if boost else ("A-6.jsonl", "B-6.jsonl", "B-1.jsonl")):
        check(digest(target / name) == evidence["replays"][name] == evidence["replays"]["A-6.jsonl"], name)
    result = {"scope": "local ABBA, not S1 qualification", "executables": evidence["executables"],
              "warm": warm, "count": count, "rounds": [], "combined": {}, "boost_comparison": boost}
    if boost:
        check(programs["A"] == programs["B"], "Use one binary to compare priority settings")
    for worlds in (1, 4):
        base = None
        groups = {"A": {}, "B": {}}
        for order, version in enumerate("ABBA", 1):
            prefix = target / f"city-{worlds}-{order}-{version}"
            exe = programs[version]
            check(digest(exe) == evidence["executables"][version], "binary changed")
            trace, phases = run(exe, prefix, worlds, warm, count, version == "B" if boost else None)
            check(digest(exe) == evidence["executables"][version], "binary changed")
            if base is None:
                base = trace
            check(trace == base, "workload or checkpoint changed")
            for name, values in phases.items():
                groups[version].setdefault(name, []).extend(values)
            row = dict(worlds=worlds, order=order, version=version,
                       csv_sha256=digest(prefix.with_suffix(".csv")),
                       trace_sha256=hashlib.sha256(json.dumps(trace, sort_keys=True).encode()).hexdigest(),
                       **summarize(phases))
            result["rounds"].append(row)
            print(prefix.name, row["elapsed_ms"]["p99"], row["work_ms"]["p99"], row["late"], flush=True)
        result["combined"][worlds] = {k: summarize(v) for k, v in groups.items()}
    with (target / "comparison.json").open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2)
        out.write("\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("replay", "compare", "replay-boost", "boost"))
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--warm", type=int, default=120)
    parser.add_argument("--count", type=int, default=900)
    args = parser.parse_args()
    files = outputs(args.baseline.resolve(), args.candidate.resolve())
    if args.mode.startswith("replay"):
        replay(files, args.directory, args.mode == "replay-boost")
    else:
        check(args.warm >= 0 and args.count >= 60 and args.warm + args.count <= 9000, "tick range")
        compare(files, args.directory, args.warm, args.count, args.mode == "boost")
