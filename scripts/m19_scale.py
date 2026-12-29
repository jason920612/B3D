"""M19-A02 實際多程序驗收。執行 python scripts/m19_scale.py --binary <b3d-game.exe>。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import mkdtemp
from threading import Lock
import time
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
HOST = Path(".runtime/game/build/b3d-game.exe")
WORLDS = ["harbor", "orchard"]
SEEDS = [7, 11, 19]
BUDGET = dict(max_instances=2, cpu_slots=2, memory_bytes=256 * 1024**2,
              storage_bytes=256 * 1024**2, max_wall_seconds=600,
              max_ticks_per_case=36000, page_size=2)


def check(condition, details):
    if not condition:
        raise RuntimeError(details)


def prepare(binary):
    """鎖定 CLI 和宿主版本。背景工作也從同一份副本啟動。"""
    base = ROOT / ".runtime/m19"
    base.mkdir(parents=True, exist_ok=True)
    work = Path(mkdtemp(dir=base, prefix="scale-"))
    print(work, flush=True)
    shutil.copytree(ROOT / "b3d", work / "b3d", ignore=shutil.ignore_patterns("__pycache__"))
    (work / HOST).parent.mkdir(parents=True)
    shutil.copyfile(binary, work / HOST)
    return work


def client(work):
    lock = Lock()

    def call(operation, targets=None, options=None, **parameters):
        request = dict(protocol="1.0", request_id=uuid4().hex, operation=operation, branch="main",
                       workspace=str(work / "ws"), options=options or {}, parameters=parameters)
        if targets is not None:
            request["targets"] = targets
        start = time.time()
        with subprocess.Popen([sys.executable, "-B", "-m", "b3d", "execute", "--stdin", "--json"],
                              cwd=work, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as cli:
            try:
                out, err = cli.communicate(json.dumps(request).encode(), timeout=120)
            except subprocess.TimeoutExpired:
                cli.kill()
                raise
        check(out, err.decode(errors="replace")[:1000])
        response = json.loads(out)
        result = response.get("result", {})
        # 大型回放留在工作空間，日誌僅保存原回應摘要。
        entry = dict(pid=cli.pid, start=start, end=time.time(), request=request, exit=cli.returncode,
                     sha256=hashlib.sha256(out).hexdigest(),
                     response=response if operation != "game.trial.inspect" else response.get("error"))
        with lock, (work / "cli.jsonl").open("a", encoding="utf-8") as log:
            print(json.dumps(entry), file=log)
        check(response["success"] and cli.returncode == 0, response.get("error", err[:1000]))
        return result

    return call


def wait_for(query, ready):
    deadline = time.monotonic() + BUDGET["max_wall_seconds"]
    while time.monotonic() < deadline:
        value = query()
        if ready(value):
            return value
        time.sleep(.1)
    raise TimeoutError("等待 CLI 狀態超時")


def snapshot(call, ids):
    rows = {}
    for trial in call("game.trial.inspect", ids, fields=["cases", "world_id"])["items"]:
        for case in trial["cases"]:
            check(not case.get("active"), "終態仍有活動租約")
            if "result" not in case:
                continue
            result = case["result"]
            raw = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            check(hashlib.sha256(raw).hexdigest() == case["raw_digest"], "案例摘要不符")
            check(result["verdict"] == "pass", result.get("reason"))
            check(sum(a["status"] == "published" for a in case["attempts"]) == 1, case["attempts"])
            key = case["case_id"]
            check(key not in rows, key)
            rows[key] = dict(world=trial["world_id"], seed=case["seed"], trial_id=trial["trial_id"],
                             attempts=case["attempts"], raw_digest=case["raw_digest"], bytes=len(raw),
                             instance_id=result["instance_id"], lock=result["lock"], ticks=result["ticks"])
    return rows


def exercise(call, plans):
    keys = [p["trial_plan_id"] for p in plans]
    ids = [p["trial_id"] for p in plans]

    def submit(key):
        return call("game.trial.run", keys, options={"async": True, "idempotency_key": key})["task_id"]

    def terminal(task):
        return wait_for(lambda: call("task.get", task_id=task),
                        lambda j: j["status"] not in ("queued", "running"))

    def first():
        return call("game.trial.inspect", ids[:1], fields=["cases"], limit=1)["items"][0]["cases"][0]

    with ThreadPoolExecutor(max_workers=2) as pool:
        task, duplicate = pool.map(submit, ["original", "original"])
        check(task == duplicate, [task, duplicate])
        case = wait_for(first, lambda c: c.get("active") or "result" in c)
        check(case.get("active"), "未及撤銷第一局")
        attempt = case["active"]
        other = pool.submit(submit, "contender")
        revoked = call("game.trial.revoke", ids[:1], attempt_id=attempt)
        check(revoked["revoked"] and revoked["case_id"] == case["case_id"], revoked)
        conflict = terminal(other.result())
        check(conflict["status"] == "failed" and conflict["error"]["code"] == "REVISION_CONFLICT", conflict)
        replacement = wait_for(first, lambda c: len(c.get("attempts", [])) >= 2)
        successor = replacement["attempts"][1]["attempt_id"]
        replay = call("game.trial.revoke", ids[:1], attempt_id=attempt)
        check(replay["revoked"] and replay["case_id"] == case["case_id"], replay)
        wait_for(lambda: call("game.trial.inspect", ids[:1], fields=["counts"]),
                 lambda page: page["items"][0]["counts"].get("pass", 0) > 0)
        call("task.cancel", task_id=task)
        partial = terminal(task)
        check(partial["status"] == "partial", partial)
        saved = snapshot(call, ids)
        check(0 < len(saved) < len(ids) * len(SEEDS), list(saved))
        retry, again = pool.map(lambda _: call("task.retry", task_id=task), range(2))
        check(retry["task_id"] == again["task_id"] != task and retry["retry_of"] == task, [retry, again])

    done = terminal(retry["task_id"])
    check(done["status"] == "succeeded", done)
    check(submit("original") == task, "原請求重送產生新工作")
    rows = snapshot(call, ids)
    check(all(rows[k] == v for k, v in saved.items()), "續跑改寫已發布的案例")
    attempts = rows[case["case_id"]]["attempts"]
    check(attempts[0]["status"] == "revoked" and attempts[1]["attempt_id"] == successor
          and attempts[1]["status"] != "revoked", attempts)
    check(sum(a["status"] == "revoked" for r in rows.values() for a in r["attempts"]) == 1, attempts)
    pairs = {(r["world"], r["seed"]) for r in rows.values()}
    check(pairs == {(w, s) for w in WORLDS for s in SEEDS} and len(rows) == len(pairs), pairs)
    check(len({r["instance_id"] for r in rows.values()}) == len(rows), "試玩實例重複")
    original, metrics = partial["result"]["metrics"], done["result"]["metrics"]
    check(original["deadline"] == metrics["deadline"], "續跑重設牆鐘配額")
    check((original["dispatches"], metrics["dispatches"]) == (1, 2), "派送次數不符")
    for meter, cases in [(original, saved), (metrics, rows)]:
        check(meter["bytes"] == sum(r["bytes"] for r in cases.values()), "實存與計費結果大小不符")
        check(meter["active"] == 0 and meter["slots"] == 2, meter)
    check(metrics["samples"][:len(original["samples"])] == original["samples"], "續跑未保留原資源紀錄")
    check(metrics["slots"] == metrics["peak"] == 2 and metrics["active"] == 0, metrics)
    check(all(0 <= n <= 2 and size <= BUDGET["storage_bytes"] for _, n, size in metrics["samples"]), metrics)
    return dict(batch=plans[0]["batch"], budget=BUDGET, trials=ids, task_id=task, duplicate=duplicate,
                contender=conflict, revoked=attempt, successor=successor, replay=replay,
                partial=partial, preserved=saved, retry=done, cases=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / HOST)
    parser.add_argument("--plan-only", action="store_true", help="只驗證 CLI 和宿主鎖，不啟動試玩")
    args = parser.parse_args()
    work = prepare(args.binary.resolve(strict=True))
    call = client(work)
    call("workspace.init", name="scale")
    plans = call("game.trial.plan", WORLDS, suite_id="lighthouse_layout_v1",
                 policy_id="driver_rules_v1", seeds=SEEDS, budget=BUDGET)["items"]
    binary = hashlib.sha256((work / HOST).read_bytes()).hexdigest()
    check(len(plans) == len(WORLDS) and len({p["batch"] for p in plans}) == 1 and
          all(p["sha256"] == binary and p["estimate"]["slots"] == 2 for p in plans), plans)
    if args.plan_only:
        print("計畫已鎖定", binary)
        return
    report = exercise(call, plans)
    path = work / "scale.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
