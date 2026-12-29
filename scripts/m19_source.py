"""以獨立 CLI 程序重現 M19-A05，僅使用臨時工作空間。"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "game/src/memory.cpp"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def matrix_summary(work):
    entries = [json.loads(line) for line in (work / "cli.jsonl").read_bytes().splitlines()]
    def result(operation):
        return next(x["response"]["result"] for x in reversed(entries)
                    if x["request"]["operation"] == "game.research." + operation and x["response"]["success"])
    report, plan = result("validate"), result("plan")
    baseline = next(x["response"]["result"]["manifest"] for x in entries
                    if x["request"]["operation"] == "game.research.inspect" and
                    x["request"]["targets"] == ["baseline"])
    candidate = result("build")
    if not (report["suite_id"] == plan["suite_id"] == "lighthouse_layout_v1" and
            report["research_plan_id"] == candidate["research_plan_id"] == plan["research_plan_id"] and
            report["build_id"] == candidate["build_id"] and report["baseline"] == baseline["build_id"] and
            report["verdict"] == "inconclusive" and report["eligible"] is False and
            report["gates"].get("missing_domain_tests") == plan["affected_tests"] and
            baseline["sha256"] != candidate["sha256"]):
        raise ValueError("Unexpected matrix scope, gates or builds")
    for name, expected in report["artifacts"].items():
        if sha(Path(name)) != expected:
            raise ValueError(f"Changed artifact {name}")
    raw = next(Path(p) for p in report["artifacts"] if Path(p).stem == report["raw_id"])
    if sha(raw) != report["raw_digest"]:
        raise ValueError("Raw validation digest mismatch")
    cases = json.loads(raw.read_bytes())["cases"]
    expected = [(world, seed) for world in ("harbor", "orchard") for seed in (7, 11, 19)]
    if [(c["world_id"], c["seed"]) for c in cases] != expected:
        raise ValueError("Expected six distinct cases")
    rows, ids = [], set()
    for case in cases:
        original = case["baseline"]
        if not case["matching_states"] or not case["matching_decisions"]:
            raise ValueError("Divergent simulation")
        for mode, build in (("baseline", baseline), ("fixed", candidate), ("closed_loop", candidate)):
            trace = case[mode]
            ids.add(trace["instance_id"])
            if not (trace["verdict"] == "pass" and trace["reason"] == "returned" and
                    trace["ticks"] == len(trace["states"]) == len(trace["inputs"]) and
                    trace["lock"]["binary"] == build["sha256"] and trace["lock"]["build_id"] == build["build_id"] and
                    trace["initial"]["world_id"] == case["world_id"] and trace["initial"]["seed"] == case["seed"] and
                    trace["binding"]["controller"] == ("cli" if mode == "fixed" else "bot") and
                    trace["reward_count"] == 1 and len(trace["checkpoints"]) == 6 and
                    all(trace[k] == original[k] for k in ("states", "inputs", "authority", "observations"))):
                raise ValueError(f"Unexpected trace {case['world_id']} {case['seed']} {mode}")
        door, = [e for e in original["authority"] if e["type"] == "interaction.resolved"
                 and e["target"] == "warehouse_door" and e["result"] == "success"]
        positions = [r[original["state_fields"].index("position_m")] for r in original["states"]]
        door_x = original["initial"]["door_bindings"]["warehouse_door"]["center_m"][0]
        player_x = door["position_m"][0]
        if not math.isclose(door_x - player_x, .38, abs_tol=1e-8):
            raise ValueError("Player did not stop at the authored collision surface")
        rows.append(dict(world=case["world_id"], seed=case["seed"], weather=original["initial"]["weather"],
                         door_x_m=door_x, player_x_m=round(player_x, 8),
                         door_tick=door["tick"], ticks=original["ticks"],
                         positions_sha256=hashlib.sha256(json.dumps(positions, separators=(",", ":")).encode()).hexdigest()))
    if (len(ids) != 18 or len({r["positions_sha256"] for r in rows}) != 6 or
            len({r["door_x_m"] for r in rows}) != 6 or len({r["weather"] for r in rows}) != 2):
        raise ValueError("Insufficient physical variation")
    return dict(suite=report["suite_id"], validation_id=report["validation_id"], raw_sha256=report["raw_digest"],
                baseline=baseline["sha256"], candidate=candidate["sha256"], runs=len(ids),
                verdict=report["verdict"], eligible=report["eligible"], rows=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true", help="重建及測試完整無視窗宿主")
    parser.add_argument("--matrix", action="store_true", help="完整宿主兩世界三種子地形試玩")
    parser.add_argument("--check-matrix", type=Path, help="從指定工作目錄重新核對矩陣證據，不重新編譯")
    options = parser.parse_args()
    if options.check_matrix:
        print(json.dumps(matrix_summary(options.check_matrix), indent=2))
        return
    host = options.host or options.matrix
    worlds = ["harbor", "orchard"] if options.matrix else ["harbor"]
    seeds = [7, 11, 19] if options.matrix else [7]
    route = "lighthouse_layout_v1" if options.matrix else "lighthouse_route_v1"
    parent = ROOT / ".runtime" / "m19"
    parent.mkdir(exist_ok=True, parents=True)
    work = Path(tempfile.mkdtemp(dir=parent))
    workspace = work / "ws"
    print(work, flush=True)

    def cli(*args, payload=None, trusted=""):
        data = subprocess.run([sys.executable, "-m", "b3d", *args, "--json"], cwd=ROOT,
                              input=json.dumps(payload).encode() if payload else None,
                              capture_output=True, env={**os.environ, "B3D_RESEARCH_TRUSTED_DIGEST": trusted})
        if not data.stdout:
            raise RuntimeError(data.stderr)
        return json.loads(data.stdout)

    def run(op, target="baseline", trusted="", error=None, **params):
        request = dict(protocol="1.0", request_id=uuid.uuid4().hex, workspace=str(workspace),
                       branch="main", operation="game.research." + op, parameters=params,
                       targets=[target] if target else [])
        if not target:
            del request['targets']
        reply = cli("execute", "--stdin", payload=request, trusted=trusted)
        with (work / "cli.jsonl").open("a", encoding="utf8") as stream:
            print(json.dumps({"request": request, "response": reply}), file=stream)
        print(op, reply.get("success"), flush=True)
        if error:
            assert not reply["success"] and reply["error"]["code"] == error, reply
            return reply["error"]
        assert reply["success"], reply
        return reply["result"]

    assert cli("workspace", "init", "a05", "--path", str(workspace))["success"]
    tool = run("analyzer.register", "door@1", min_ticks=8, ignore=["dialogue"])
    found = run("analyzer.list", None)["items"][0]
    assert tool == found
    result = run("analyzer.run", found["analyzer_id"], **found["example"])
    assert result["stalls"] == [{"checkpoint": "door", "tick": 0, "end_tick": 8}]
    modules = ["assets", "physics", "play", "trial"] if host else ["memory"]
    blender = ROOT / ".runtime/blender/blender.exe"
    locks = [ROOT / SOURCE, blender, ROOT / ".runtime/blender-4.5.18.json"]
    before = {str(path): sha(path) for path in locks}
    source = run("source", paths=[SOURCE], modules=modules)
    row = source["files"][0]
    old = "auto result = ledger_->totals;"
    new = old + "\n    result.holders.reserve(ledger_->allocations.size());"
    assert row["content"].count(old) == 1

    budget = {"max_wall_seconds": 1800, "max_storage_bytes": 2**31} if host else {"max_wall_seconds": 900}

    def prepare(body):
        patch = run("patch", source_digest=source["source_digest"], modules=modules,
                    changes=[dict(path=SOURCE, action="replace", old_digest=row["digest"], content=body)])
        plan = run("plan", hypothesis="按記憶體配置數預留持有人清單容量以減少配置",
                   source_digest=source["source_digest"], patch_id=patch["patch_id"],
                   budget=budget, gates={"pairs": 10},
                   suite_id=route if host else "memory_v1",
                   **({"worlds": worlds, "seeds": seeds} if host else {}),
                   counterexamples=["多位讀者共用同一頁"])
        assert "M19-A02" in plan["affected_tests"]
        return plan["research_plan_id"], patch["candidate_source_digest"]

    bad, trusted = prepare(row["content"].replace(old, old + "\n#error M19_EXPECTED_BAD_MEMORY"))
    run("build", bad, error="CAPABILITY_UNAVAILABLE")
    failure = run("build", bad, trusted, error="EXECUTION_FAILED")
    log = Path(failure["details"]["log"])
    diagnostic = log.read_bytes()
    assert b"M19_EXPECTED_BAD_MEMORY" in diagnostic and b"memory.cpp" in diagnostic, log
    good, trusted = prepare(row["content"].replace(old, new))
    candidate = run("build", good, trusted)
    assert candidate["source_digest"] == trusted
    inspection = run("inspect", candidate["build_id"])
    assert not inspection["missing"]
    original = run("inspect")
    assert not original["missing"]
    baseline = original["manifest"]
    assert baseline["sha256"] != candidate["sha256"]
    if options.matrix:
        report = run("validate", candidate["build_id"], trusted, research_plan_id=good)
        outputs = dict(validation=report, matrix=matrix_summary(work))
    elif host:
        report = run("validate", candidate["build_id"], trusted, research_plan_id=good)
        assert report["verdict"] == "inconclusive" and not report["eligible"], report["gates"]
        raw = next(Path(p) for p in report["artifacts"] if Path(p).stem == report["raw_id"])
        assert sha(raw) == report["raw_digest"]
        case, = json.loads(raw.read_bytes())["cases"]
        assert case["matching_states"]
        outputs = {}
        for mode in ("baseline", "fixed", "closed_loop"):
            trace = case[mode]
            assert trace["verdict"] == "pass" and trace["states"] == case["baseline"]["states"]
            outputs[mode] = dict(ticks=trace["ticks"], events=trace["events"], rewards=trace["reward_count"])
        outputs["validation"] = report
    else:
        outputs = [subprocess.check_output([m["executable"]]).decode() for m in [baseline, candidate]]
        assert outputs[0] == outputs[1] and "quota OK" in outputs[0]
    after = {str(path): sha(path) for path in locks}
    assert before == after
    original_files = {name: sha(ROOT / name) for name in baseline["source_files"]}
    assert original_files == baseline["source_files"]
    snapshot = run("source", paths=[], modules=modules, limit=1)
    assert snapshot["source_digest"] == source["source_digest"]
    assert snapshot["next_cursor"] == 1
    report = dict(acceptance="M19-A05", before=before, after=after, analyzer=result, outputs=outputs,
                  original_files_after=original_files, baseline=baseline, candidate=candidate,
                  failure=failure, evidence=str(work / "cli.jsonl"))
    (work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
    print("M19-A05 pass", work / "report.json")


if __name__ == "__main__":
    main()

