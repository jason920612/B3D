"""M19 Linux 實測。限已檢閱的本機來源，僅自動授權指定的固定測例。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]


def require(condition, details):
    if not condition:
        raise RuntimeError(details)


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def tree_digest(modules, files):
    payload = json.dumps(dict(modules=modules, files=files), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def exercise(profile, work):
    workspace = work / profile
    trial = profile in ("trial", "trial-early")
    host = profile == "host"
    source_path = "game/trial/query.hpp" if trial else "game/src/memory.cpp"
    modules = {} if host else {"modules": ["trial" if trial else "memory"]}
    suite = "lighthouse_route_v1" if host else ("collision_v1" if trial else "memory_v1")
    evidence = work / (profile + ".jsonl")

    def cli(*args, request=None, trusted=""):
        p = subprocess.run([sys.executable, "-m", "b3d", *args, "--json"], cwd=ROOT,
                           input=json.dumps(request).encode(), capture_output=True,
                           env={**os.environ, "B3D_RESEARCH_TRUSTED_DIGEST": trusted})
        require(p.stdout, p.stderr)
        reply = json.loads(p.stdout)
        with evidence.open("a", encoding="utf8") as stream:
            print(json.dumps(dict(request=request, response=reply)), file=stream)
        return reply

    def run(op, target="baseline", trusted="", error=None, **params):
        request = dict(protocol="1.0", request_id=uuid4().hex, workspace=str(workspace), branch="main",
                       operation="game.research." + op, parameters=params, targets=[target])
        print(profile, op, target, error or "success", flush=True)
        reply = cli("execute", "--stdin", request=request, trusted=trusted)
        if error:
            require(not reply["success"] and reply["error"]["code"] == error, reply.get("error"))
            return reply["error"]
        require(reply["success"], reply.get("error"))
        return reply["result"]

    init = cli("workspace", "init", profile, "--path", str(workspace))
    require(init["success"], init)
    source = run("source", paths=[source_path], **modules)
    row, = source["files"]
    require(sha(ROOT / source_path) == row["digest"], source_path)
    if profile == "trial-early":
        old = "const double speed = delta - velocity;"
        new = old + "\n    if (x < 0 && x + speed < 0) return -1;"
        hypothesis = "排除全程位於首堵牆前方的掃掠"
    elif trial:
        old = "for (double left : walls) {"
        new = """const double a = std::min(x,x+speed)-0.125;
    const double b = std::max(x,x+speed);
    for (auto it=std::lower_bound(walls.begin(),walls.end(),a);it!=walls.end() && *it<=b;++it) {
        const double left = *it;"""
        hypothesis = "以有序牆面縮短掃掠查詢，保留第一次碰撞時間"
    else:
        old = "auto result = ledger_->totals;"
        new = old + "\n    result.holders.reserve(ledger_->allocations.size());"
        hypothesis = "按配置數預留記憶體持有者清單"
    require(row["content"].count(old) == 1, old)

    def prepare(change):
        content = row["content"].replace(old, change)
        patch = run("patch", source_digest=source["source_digest"], **modules,
                    changes=[dict(path=source_path, action="replace", old_digest=row["digest"], content=content)])
        plan = run("plan", source_digest=source["source_digest"], patch_id=patch["patch_id"],
                   hypothesis=hypothesis, suite_id=suite, gates={"pairs": 10},
                   budget=dict(max_wall_seconds=1800, max_storage_bytes=2**31),
                   **({"worlds": ["harbor"], "seeds": [7]} if host else {}))
        files = plan["read_set"]
        require(tree_digest(source["modules"], files) == source["source_digest"], "baseline digest")
        for name, expected in files.items():
            path = ROOT / name
            require(path.resolve() == path and path.is_relative_to(ROOT) and sha(path) == expected, name)
        changed = {**files, source_path: hashlib.sha256(content.encode()).hexdigest()}
        trusted = tree_digest(source["modules"], changed)
        require(plan["candidate_source_digest"] == patch["candidate_source_digest"] == trusted, "candidate digest")
        return plan["research_plan_id"], trusted

    bad, trusted = prepare(old + "\n#error M19_EXPECTED_FAILURE")
    run("build", bad, error="CAPABILITY_UNAVAILABLE")
    error = run("build", bad, trusted, error="EXECUTION_FAILED")
    log = error["details"]["log"]
    require(b"M19_EXPECTED_FAILURE" in Path(log).read_bytes(), log)
    run("build", bad, trusted, error="RESOURCE_EXHAUSTED")
    good, trusted = prepare(new)
    candidate = run("build", good, trusted)
    original = run("inspect")
    baseline = original["manifest"]
    require(not original["missing"] and not run("inspect", candidate["build_id"])["missing"], "inspect")
    require(candidate["source_digest"] == trusted and baseline["source_digest"] == source["source_digest"]
            and baseline["sha256"] != candidate["sha256"], "build identity")
    for key in ("toolchain_digest", "dependencies"):
        require(baseline[key] == candidate[key], key)
    for name, expected in baseline["source_files"].items():
        require(sha(ROOT / name) == expected, name)
    result = dict(baseline=baseline["sha256"], candidate=candidate["sha256"], build_id=candidate["build_id"],
                  plan=good, trusted=trusted, failed_log=log, evidence=str(evidence))
    if host or trial:
        report = run("validate", candidate["build_id"], trusted, research_plan_id=good)
        raw = next(Path(p) for p in report["artifacts"] if Path(p).stem == report["raw_id"])
        require(sha(raw) == report["raw_digest"], raw)
        data = json.loads(raw.read_bytes())
        if trial:
            require(report["gates"].get("wrong_hits") == 0 and len(data["pairs"]) == 10, report["gates"])
            result["gates"] = report["gates"]
        else:
            case, = data["cases"]
            require(case["matching_states"] and case["matching_decisions"], "trial disagreement")
            result["ticks"] = {mode: case[mode]["ticks"] for mode in ("baseline", "fixed", "closed_loop")}
            for mode in result["ticks"]:
                require(case[mode]["verdict"] == "pass" and case[mode]["reward_count"] == 1, mode)
        result.update(raw=str(raw), verdict=report["verdict"], eligible=report["eligible"])
        print(profile, "validation", result["verdict"], "eligible", result["eligible"], flush=True)
    else:
        outputs = [subprocess.check_output([b["executable"]], timeout=60) for b in (baseline, candidate)]
        require(outputs[0] == outputs[1] and b"quota OK" in outputs[0], outputs)
        result["output"] = outputs[0].decode()
    (work / (profile + ".json")).write_text(json.dumps(result, indent=2), encoding="utf8")
    print(profile, "build and correctness pass", evidence, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["memory", "trial", "trial-early", "host", "all"], default="all")
    options = parser.parse_args()
    require(sys.platform == "linux", "Linux required")
    parent = ROOT / ".runtime" / "m19"
    parent.mkdir(parents=True, exist_ok=True)
    directory = Path(tempfile.mkdtemp(dir=parent, prefix="linux-"))
    print(directory, flush=True)
    for name in (["memory", "trial", "host"] if options.profile == "all" else [options.profile]):
        exercise(name, directory)
