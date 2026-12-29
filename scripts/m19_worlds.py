"""以 65 個獨立世界、每頁八局驗收原生試玩。"""
import argparse
import hashlib
import json
from pathlib import Path
import time

from m19_scale import ROOT, HOST, BUDGET, prepare, client, check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / HOST)
    args = parser.parse_args()
    work = prepare(args.binary.resolve(strict=True))
    binary = hashlib.sha256((work / HOST).read_bytes()).hexdigest()
    start = time.monotonic()
    call = client(work)
    call("workspace.init", name="worlds")
    worlds = [f"island-{i:03d}" for i in range(65)]
    budget = dict(BUDGET, max_instances=8, cpu_slots=8, page_size=8, memory_bytes=1024**3)
    plans = call("game.trial.plan", worlds, suite_id="lighthouse_layout_v1",
                 policy_id="driver_rules_v1", seeds=[7], budget=budget)["items"]
    check(len({p["world_lock"] for p in plans}) == len(worlds), "世界鎖重複")
    task = call("game.trial.run", [p["trial_plan_id"] for p in plans],
                options={"async": True, "idempotency_key": "worlds"})
    while task["status"] in ("running", "queued"):
        check(time.monotonic() - start < 660, "等待驗收逾時")
        time.sleep(1)
        task = call("task.get", task_id=task["task_id"])
    check(task["status"] == "succeeded", task.get("error"))
    metrics = task["result"]["metrics"]
    check(1 < metrics["peak"] <= metrics["slots"] <= 8 and metrics["active"] == 0, metrics)
    rows = []
    for offset in range(0, len(plans), budget["page_size"]):
        page = plans[offset:offset + budget["page_size"]]
        items = call("game.trial.inspect", [p["trial_id"] for p in page],
                     fields=["world_id", "cases"])["items"]
        for plan, item in zip(page, items, strict=True):
            case, = item["cases"]
            result = case["result"]
            initial = result["initial"]
            params = result["lock"]["parameters"]
            world = plan["world_id"]
            check(world == item["world_id"] == initial["world_id"] == params["world_id"], world)
            check(plan["trial_id"] == item["trial_id"] and plan["sha256"] == result["lock"]["binary"] == binary, world)
            check(case["seed"] == params["seed"] == initial["seed"] == 7, world)
            check(result["verdict"] == "pass" and not case["active"], world)
            attempt, = case["attempts"]
            check(attempt["status"] == "published" and attempt["task_id"] == task["task_id"], world)
            raw = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            check(case["raw_digest"] == hashlib.sha256(raw).hexdigest(), world)
            rows.append(dict(world=world, world_lock=plan["world_lock"], trial_id=item["trial_id"],
                             case_id=case["case_id"], instance_id=result["instance_id"],
                             weather=initial["weather"], attempt=attempt, ticks=result["ticks"],
                             raw_digest=case["raw_digest"], bytes=len(raw)))
    check({r["world"] for r in rows} == set(worlds), "世界集合有缺漏")
    for key in ("trial_id", "case_id", "instance_id", "raw_digest"):
        check(len({r[key] for r in rows}) == len(worlds), key)
    check(sum(r["bytes"] for r in rows) == metrics["bytes"] <= budget["storage_bytes"], "實存數不符")
    report = dict(binary=binary, budget=budget, task=task, cases=rows, seconds=time.monotonic()-start)
    path = work / "worlds.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
