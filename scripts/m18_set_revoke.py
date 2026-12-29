"""使用各入口自行取得的真實試玩租約撤銷，重讀時確認後繼只發布一次。"""
import json
from pathlib import Path
import re
import time


def build(ctx):
    plan = ctx.seed("game.trial.plan", [ctx.world], dict(
        suite_id="lighthouse_route_v1", policy_id="driver_rules_v1", seeds=[7],
        budget=dict(max_instances=1, max_wall_seconds=140, max_ticks_per_case=36000)
    ))["items"][0]
    (ctx.path / "m18-revoke-plan.json").write_text(json.dumps({
        "trial_id": plan["trial_id"], "trial_plan_id": plan["trial_plan_id"]
    }), encoding="utf8")
    ctx.add("game.trial.revoke", [plan["trial_id"]],
            {"attempt_id": "$setup.active.items.0.cases.0.active"},
            read=("m18.revoke_record", [], {"case_id": "$result.case_id"}))


def prepare(workspace: Path):
    from m18_matrix import call, load, result, write
    plan = load(workspace / "m18-revoke-plan.json")
    if (workspace / "m18-revoke-job.json").exists():
        raise RuntimeError("需要未曾提交此試玩的獨立測試副本")
    run = call(workspace, "game.trial.run", [plan["trial_plan_id"]], {},
               persistent=True, options={"async": True})
    task = result(run)["task_id"]
    write(workspace / "m18-revoke-job.json", run)
    packets = {"run": run}
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        inspect = call(workspace, "game.trial.inspect", [plan["trial_id"]], {"fields": ["cases"]})
        case = result(inspect)["items"][0]["cases"][0]
        if case.get("active"):
            attempt, = case["attempts"]
            assert attempt["task_id"] == task and attempt["status"] == "running"
            assert attempt["attempt_id"] == case["active"] and "result" not in case
            return dict(packets, active=inspect)
        if "result" in case:
            raise RuntimeError("試玩已結束，未取得有效租約")
        packets[f"poll{len(packets)}"] = inspect
        time.sleep(.05)
    raise TimeoutError("未及取得試玩租約")


def read_record(workspace: Path, params: dict):
    from b3d.game import data_root
    from b3d.m19state import digest, load
    key = params["case_id"]
    if not re.fullmatch(r"case_[0-9a-f]{64}", key):
        raise ValueError("試玩案例識別碼錯誤")
    folder = data_root(workspace, "main") / "trial"
    if folder.resolve() != folder or not folder.is_relative_to(workspace.resolve()):
        raise ValueError("試玩資料夾不在測試工作空間中")
    deadline = time.monotonic() + 135
    while time.monotonic() < deadline:
        case = load(folder, key)
        if case["attempts"][0]["status"] != "revoked":
            raise ValueError("原租約未撤銷")
        if "result" in case:
            assert case["raw_digest"] == digest(case["result"])
            return {k: case[k] for k in ("case_id", "seed", "attempts", "active", "raw_digest")} | {
                "verdict": case["result"]["verdict"], "ticks": case["result"]["ticks"]}
        time.sleep(.2)
    raise TimeoutError("後繼試玩未在期限內發布")


def compare(case, result, reading):
    original, successor = reading["attempts"]
    assert [original["generation"], successor["generation"]] == [1, 2]
    assert original["task_id"] == successor["task_id"]
    assert original["attempt_id"] == case["parameters"]["attempt_id"] != successor["attempt_id"]
    assert original["status"] == "revoked" and successor["status"] == "published"
    assert original["end"] <= successor["start"] <= successor["end"]
    assert reading["active"] is None and reading["verdict"] == "pass" and reading["ticks"] > 0
    return result, dict(case_id=reading["case_id"], revoked=original["status"] == "revoked")


def cleanup(workspace: Path):
    from m18_matrix import call, load, result
    path = workspace / "m18-revoke-job.json"
    if not path.is_file():
        return
    task = result(load(path))["task_id"]
    query = {"task_id": task}
    deadline = time.monotonic() + 10
    while True:
        job = result(call(workspace, "task.get", [], query))
        if job["status"] not in ("queued", "running"):
            return
        if time.monotonic() >= deadline:
            result(call(workspace, "task.cancel", [], query))
            return
        time.sleep(.2)
