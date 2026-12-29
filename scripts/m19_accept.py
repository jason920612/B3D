"""M19-A02、A06–08。執行 python scripts/m19_accept.py，或指定 m19_candidates.py 回傳的目錄。"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import subprocess
import time
from uuid import uuid4

from m19_candidates import call, create, ROOT
from b3d import B3DError
from b3d.m19state import directory, digest
from b3d import game_jobs


def attempt(fn):
    try:
        return fn()
    except B3DError as e:
        return {"code": e.code, "details": e.details}


def schedule(ws, channel="preview", suite="collision_v1"):
    result = call(ws, "trial.plan", ["harbor", "orchard"], suite_id=suite,
                  policy_id="sweep_v1" if suite == "collision_v1" else "driver_rules_v1",
                  seeds=[7, 11, 19], budget=dict(max_instances=2, max_ticks_per_case=36000,
                                                max_wall_seconds=600, page_size=2), channel=channel)
    return result["items"]


def trial(ws, suite="collision_v1"):
    plans = schedule(ws, suite=suite)
    ids = [m["trial_id"] for m in plans]
    request = dict(protocol="1.0", request_id=uuid4().hex, operation="game.trial.run", branch="main",
                   workspace=str(ws), targets=[m["trial_plan_id"] for m in plans],
                   options={"async": True}, parameters={})
    proc = subprocess.run([sys.executable, "-m", "b3d", "execute", "--stdin", "--json"], cwd=ROOT,
                          input=json.dumps(request).encode(), capture_output=True, check=True)
    tid = json.loads(proc.stdout)["result"]["task_id"]
    revoked = None
    deadline = time.monotonic()+600
    while time.monotonic() < deadline:
        if not revoked:
            for t in call(ws, "trial.inspect", ids)["items"]:
                for case in t["cases"]:
                    if case.get("active"):
                        ack = attempt(lambda: call(ws, "trial.revoke", t["trial_id"], attempt_id=case["active"]))
                        if ack.get("revoked"):
                            revoked = ack
                            break
                if revoked:
                    break
        job = game_jobs.dispatch(ws, dict(operation="task.get", parameters={"task_id": tid}))
        if job["status"] not in ("running", "queued"):
            break
        time.sleep(.003 if not revoked else .2)
    assert job["status"] == "succeeded", job
    pages = call(ws, "trial.inspect", ids)["items"]
    cases = [c for t in pages for c in t["cases"]]
    assert revoked and len({c["case_id"] for c in cases}) == 6, [c["attempts"] for c in cases]
    assert all(sum(a["status"] == "published" for a in c["attempts"]) == 1 for c in cases)
    assert sum(len(c["attempts"]) for c in cases) == 7
    assert all(c["result"]["verdict"] == "pass" for c in cases), [t["counts"] for t in pages]
    assert 0 < job["result"]["metrics"]["peak"] <= 2
    return {"trials": ids, "revoked": revoked, "task_id": tid, "metrics": job["result"]["metrics"],
            "snapshots": [digest(t["cases"]) for t in pages]}


def evaluate(base, name, variant):
    b = json.loads((base/(name+"-"+variant+".json")).read_text())
    os.environ["B3D_RESEARCH_TRUSTED_DIGEST"] = b["source_digest"]
    r = call(base/name, "research.validate", b["build_id"], research_plan_id=b["research_plan_id"])
    print(name, variant, r["gates"], flush=True)
    (base/(name+"-"+variant+"-report.json")).write_text(json.dumps(r))
    return r


def accept(base):
    ws = base/"primary"
    os.environ["B3D_RESEARCH_GRANTS"] = "promote,rollback"

    def promote(r, workspace=ws):
        return attempt(lambda: call(workspace, "research.promote", r["build_id"],
                                    channel="preview", expected="baseline", validation_id=r["validation_id"]))

    reports = []
    for v, verdict in [("miss", "fail"), ("short", "inconclusive"), ("good", "pass")]:
        r = evaluate(base, "primary", v)
        reports.append(r)
        assert r["verdict"] == verdict, r["gates"]
        if verdict != "pass":
            assert promote(r)["code"] == "PLAN_EXPIRED"
    assert reports[0]["gates"]["wrong_hits"] > 0 and reports[0]["gates"]["median"] < 1
    os.environ["B3D_RESEARCH_GRANTS"] = "rollback"
    denied = promote(r)
    assert denied["code"] == "PERMISSION_DENIED"
    os.environ["B3D_RESEARCH_GRANTS"] = "promote,rollback"
    current = evaluate(base, "primary", "good")
    stale = promote(r)
    assert stale["code"] == "PLAN_EXPIRED" and current["eligible"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        race = list(pool.map(promote, [current, current]))
    assert sum(x.get("code") == "REVISION_CONFLICT" for x in race) == 1, race
    assert sum(x.get("build_id") == r["build_id"] for x in race) == 1
    old = trial(ws)
    rollback = call(ws, "research.rollback", "baseline", channel="preview", expected=r["build_id"])
    assert [digest(t["cases"]) for t in call(ws, "trial.inspect", old["trials"])["items"]] == old["snapshots"]
    plans = schedule(ws)
    assert all(t["build_id"] == "baseline" for t in plans)
    new = call(ws, "trial.run", [t["trial_plan_id"] for t in plans])
    assert all(t["counts"] == {"pass": 3} for t in new["items"])
    comparisons = [call(ws, "trial.compare", baseline["trial_id"], candidate_trial_id=candidate)
                   for baseline, candidate in zip(plans, old["trials"])]
    assert all(not x["eligible"] and len(x["items"]) == 3 and all(
        pair["paired"] and pair["first_divergence"] is None and pair["tick_delta"] == 0
        for pair in x["items"]) for x in comparisons)
    replica = evaluate(base, "replica", "good")
    assert replica["eligible"] and replica["source_digest"] == r["source_digest"]
    assert replica["dependencies"] == r["dependencies"] and replica["toolchain"] == r["toolchain"]
    d = directory(base/"replica", {})
    raw = d/(replica["raw_id"]+".json")
    moved = raw.with_suffix(".held")
    raw.rename(moved)
    try:
        missing = promote(replica, base/"replica")
        assert missing["code"] == "PLAN_EXPIRED" and missing["details"]["missing"][0]["sha256"] == replica["raw_digest"]
    finally:
        moved.rename(raw)
    evidence = dict(A02=old, A06=[x["gates"] for x in reports],
                    A07=dict(denied=denied, stale=stale, race=race, rollback=rollback,
                             after=new, comparisons=comparisons),
                    A08=dict(replica=replica["validation_id"], missing=missing))
    (base/"acceptance.json").write_text(json.dumps(evidence, indent=2))
    print(base/"acceptance.json")


if __name__ == "__main__":
    accept(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else create())
