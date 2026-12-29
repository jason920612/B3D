"""在原驗收工作區核對三種結果，僅輸出不含私人路徑的摘要。"""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import m19bench, m19profile, m19validation
from b3d.m19state import digest, file_digest, load
from b3d.m19trial import verify_files


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def evidence(d, work, vid, verdict, reason):
    report = load(d, vid)
    cli = load(work, vid)
    payload = {k: v for k, v in cli.items() if k not in ("status", "task_id")}
    require(report == payload and digest(report) == load(d, "report_digests")[vid], vid)
    require(report["verdict"] == verdict and report["eligible"] == (verdict == "pass")
            and report["gates"]["reason"] == reason, reason)
    verify_files(report["artifacts"])
    require(file_digest(d / (report["raw_id"] + ".json")) == report["raw_digest"], "raw digest")
    summary = dict(validation_id=vid, verdict=verdict, reason=reason, eligible=report["eligible"],
                   raw_sha256=report["raw_digest"], candidate_source=report["source_digest"])
    return report, summary


def summarize(folder):
    work = Path(folder).resolve()
    baseline, = (work / "ws").rglob("baseline.json")
    d = baseline.parent
    a = load(d, "baseline")
    acceptance = load(work, "acceptance")
    vid = acceptance["validation_id"]
    report, output = evidence(d, work, vid, "pass", "qualified")
    b = load(d, report["build_id"])
    m19validation.verify_report(d, b["build_id"], vid, a["build_id"])
    plan = load(d, report["research_plan_id"])
    require(not m19profile.preflight(a, b, plan) and m19validation._stats_only(a, b), "scope")
    raw = load(d, report["raw_id"])
    coverage = m19profile.coverage(raw["cases"], a, b)
    require(coverage == report["gates"]["coverage"] and coverage["complete"], "coverage")
    require([m19validation._route_comparison(row) for row in raw["cases"]] == report["gates"]["comparisons"],
            "comparisons")
    performance = {}
    for mode in ("single", "dual"):
        samples = raw["performance"][mode]
        stats = m19bench.summarize(samples)
        recorded = report["gates"]["performance"][mode]
        require(stats["verdict"] == "pass" and stats["wrong_hits"] == recorded["wrong_observations"] == 0
                and all(recorded[k] == v for k, v in stats.items() if k not in ("version", "wrong_hits")), mode)
        table = []
        for i, pair in enumerate(samples["pairs"]):
            require(pair["order"] == ["baseline", "candidate"][::1 if i%2 == 0 else -1], "order")
            row = dict(seed=pair["seed"], order=pair["order"])
            for key in pair["order"]:
                row[key] = {k: pair[key][k] for k in ("startup_ns", "p95_ns", "peak_bytes", "steady_throughput")}
            table.append(row)
        performance[mode] = dict(summary=recorded, measurements=table)
    denied = []
    for group, expected, why in (("limited", "inconclusive", "case_budget"), ("rejected", "fail", "memory_test")):
        directory = work / group
        negative, = directory.glob("validation-*.json")
        result, item = evidence(d, directory, negative.stem, expected, why)
        require("performance" not in result["gates"] and
                load(directory, "rejected-"+negative.stem)["code"] == "PLAN_EXPIRED", group)
        denied.append(item)
    history = load(d, "channels")
    require(history["preview"] == "baseline" and acceptance["rollback"] == history["history"][-1], "rollback")
    switch = load(work, "switch")
    require(switch["denied"]["code"] == "PERMISSION_DENIED" and switch["missing"]["code"] == "PLAN_EXPIRED",
            "negative controls")
    output.update(scope=report["scope"], baseline_source=a["source_digest"], baseline=a["sha256"],
                  candidate=b["sha256"], environment=report["environment"], toolchain_digest=b["toolchain_digest"],
                  patch_id=b["patch_id"], suite=plan["suite_id"], coverage=coverage,
                  impact=report["gates"]["impact"], performance=performance, negative_controls=denied,
                  preview=[{k: e[k] for k in ("action", "previous", "build_id")} for e in history["history"]],
                  acceptance_sha256=file_digest(work / "acceptance.json"))
    return output


if __name__ == "__main__":
    print(json.dumps(summarize(sys.argv[1]), indent=2))
