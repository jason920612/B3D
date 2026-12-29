"""分支內的多世界試玩。整批只允許一個派送端，租約依嘗試編號發佈。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from collections import Counter
import itertools
import os
from pathlib import Path
import platform
import sqlite3
import time
from uuid import uuid4

from . import B3DError
from .m19state import directory, load, save, digest, file_digest, locked, encoded

MEMORY = 96 * 1024**2
STORAGE = 2 * 1024**2


def environment():
    return {"platform": platform.platform(), "machine": platform.machine(),
            "processor": platform.processor(), "python": platform.python_version(), "cpu": os.cpu_count()}


def verify_files(artifacts):
    missing = [{"path": p, "sha256": h} for p, h in artifacts.items()
               if not Path(p).is_file() or file_digest(p) != h]
    if missing:
        raise B3DError("PLAN_EXPIRED", "必要產物已變動或缺失。", {"missing": missing})


def check_build(b):
    verify_files({**b["artifacts"], b["executable"]: b["sha256"]})
    if b["build_id"] != "baseline" and os.getenv("B3D_RESEARCH_TRUSTED_DIGEST") != b["source_digest"]:
        raise B3DError("PERMISSION_DENIED", "請先授權此候選來源摘要。")


def resolve(d, channel, suite):
    from .game import runtime_binary
    build_id = load(d, "channels", {}).get(channel, "baseline")
    b = load(d, build_id, None)
    if b is None and build_id == "baseline" and suite != "collision_v1":
        path = runtime_binary("game.trial.island")
        if not path or not path.is_file():
            raise B3DError("CAPABILITY_UNAVAILABLE", "請先建置含 trial、play 的宿主。")
        b = {"build_id": build_id, "executable": str(path), "sha256": file_digest(path), "artifacts": {}}
    modules = b.get("modules") if b else None
    required = "network" if suite == "key_contest_v1" else "play"
    if (not b or (suite == "collision_v1") != (modules == ["trial"])
            or (modules and suite != "collision_v1" and not {required, "trial"}.issubset(modules))):
        raise B3DError("CAPABILITY_UNAVAILABLE", "通道尚無相容的套件建置。")
    check_build(b)
    return b


def suite_info(suite, policy):
    if suite == "collision_v1" and policy == "sweep_v1":
        return ["thin_wall", "moving", "unloaded"], file_digest(Path(__file__).with_name("m19bench.py"))
    from . import m19player
    if suite not in m19player.SUITES or policy not in m19player.POLICIES:
        raise B3DError("NOT_FOUND", "找不到套件或策略。")
    return m19player.SUITES[suite], file_digest(m19player.__file__)


def plan(root, request):
    d, p = directory(root, request), request["parameters"]
    worlds = request["targets"]
    if len(set(worlds)) != len(worlds) or len(set(p["seeds"])) != len(p["seeds"]):
        raise B3DError("INVALID_ARGUMENT", "世界和種子必須唯一。")
    events, policy_digest = suite_info(p["suite_id"], p["policy_id"])
    b = resolve(d, p.get("channel", "stable"), p["suite_id"])
    budget = p["budget"]
    slots = min(os.cpu_count() or 1, budget["max_instances"], budget.get("cpu_slots", 64),
                budget.get("memory_bytes", MEMORY*64)//MEMORY)
    count = len(worlds)*len(p["seeds"])
    batch = uuid4().hex
    plans = ["tp_" + digest([batch, w])[:32] for w in worlds]
    env = environment()
    items = []
    for world, key in zip(worlds, plans):
        item = dict(p, world_id=world, trial_plan_id=key, trial_id="trial_" + key[3:],
                    batch=batch, build_id=b["build_id"], executable=b["executable"],
                    sha256=b["sha256"], policy_digest=policy_digest, events=events, environment=env,
                    estimate={"memory_bytes_per_instance": MEMORY, "storage_bytes_total": STORAGE*count,
                              "slots": slots, "cases": count}, missing=[] if slots else ["memory_bytes"])
        item["world_lock"] = digest([world, p["suite_id"], b["sha256"], events])
        items.append(item)
    # 一份成員清單，避免每個世界都複製整批識別碼。
    for item in items:
        save(d, item["trial_plan_id"], item)
        save(d, item["trial_id"], {"trial_plan_id": item["trial_plan_id"], "trial_id": item["trial_id"]})
    save(d, "members_" + batch, {m["trial_plan_id"]: digest(m) for m in items})
    return {"items": items}


def _read_plan(d, key):
    m = load(d, key)
    if m.get("trial_plan_id") != key or "batch" not in m:
        raise B3DError("INVALID_ARGUMENT", "非試玩計畫。")
    return m


def _case_id(m, seed):
    return "case_" + digest([m["trial_id"], seed, m["world_lock"], m["policy_digest"], m["environment"]])


def _owner(d, trial):
    data = load(d, trial)
    if data.get("trial_id") != trial or not trial.startswith("trial_"):
        raise B3DError("INVALID_ARGUMENT", "非試玩識別碼。")
    return _read_plan(d, data["trial_plan_id"])


def revoke(root, request):
    d = directory(root, request)
    m = _owner(d, request["targets"][0])
    attempt = request["parameters"]["attempt_id"]
    for seed in m["seeds"]:
        key = _case_id(m, seed)
        record = load(d, key, {})
        if any(a["attempt_id"] == attempt for a in record.get("attempts", [])):
            with locked(d):
                record = load(d, key)
                if record.get("active") == attempt and not record.get("result"):
                    record["attempts"][-1].update(status="revoked", end=time.time())
                    record["active"] = None
                    save(d, key, record)
                if any(a["attempt_id"] == attempt and a["status"] == "revoked"
                       for a in record["attempts"]):
                    return {"revoked": True, "case_id": key}
            break
    raise B3DError("REVISION_CONFLICT", "嘗試已發布或租約已更換。")


def cancelled(d, request):
    return (d.parent / (request["request_id"] + ".cancel")).exists()


def play(root, request, case):
    if case["suite_id"] == "collision_v1":
        from .m19bench import single
        return single(case)
    from .m19player import play as driver
    return driver(root, request, case)


@contextmanager
def _publication(d, request):
    """與撤銷、task.cancel、租約到期序列化。耗時的宿主呼叫在鎖外執行。"""
    from . import game_jobs, store
    with locked(d):
        task = request["request_id"]
        if not task.startswith("game_"):
            yield not cancelled(d, request)
            return
        with game_jobs._db(d.parent) as db, store.transaction(db):
            row = game_jobs._expire(db, d.parent, game_jobs._get(db, task))
            yield (row["status"] == "running" and row["lease"] > time.time()
                   and not row["cancel_requested"] and not cancelled(d, request))


def _sample(metrics, delta):
    metrics["active"] += delta
    metrics["peak"] = max(metrics["peak"], metrics["active"])
    metrics["samples"].append([time.time(), metrics["active"], metrics["bytes"]])
    del metrics["samples"][:-512]


def _worker(root, request, d, m, seed, deadline, metrics):
    key = _case_id(m, seed)
    budget = m["budget"]
    while not cancelled(d, request):
        aid = "attempt_" + uuid4().hex
        with _publication(d, request) as allowed:
            if not allowed or metrics.get("exhausted"):
                return
            if time.monotonic() >= deadline:
                metrics["exhausted"] = "wall_budget"
                return
            record = load(d, key, {"case_id": key, "seed": seed, "attempts": []})
            if "result" in record:
                return
            record["active"] = aid
            record["attempts"].append({"attempt_id": aid, "generation": len(record["attempts"]) + 1,
                                       "task_id": request["request_id"],
                                       "status": "running", "start": time.time()})
            save(d, key, record)
            _sample(metrics, 1)
            save(d, "metrics_" + m["batch"], metrics)
        start = time.monotonic()
        try:
            if start >= deadline:
                raise B3DError("BUDGET_EXCEEDED", "試玩時間已用盡。")
            remaining = {**budget, "max_wall_seconds": deadline-start}
            result = play(root, request, dict(m, attempt_id=aid, seed=seed, budget=remaining))
        except B3DError as e:
            result = {"verdict": "fail" if e.code == "EXECUTION_FAILED" else "inconclusive",
                      "reason": e.code, "diagnostic": str(e), "details": e.details}
        result.update(seconds=time.monotonic()-start)
        size = len(encoded(result))
        raw_digest = digest(result)
        with _publication(d, request) as allowed:
            record = load(d, key)
            if record.get("active") != aid:
                _sample(metrics, -1)
                continue
            if time.monotonic() >= deadline:
                metrics["exhausted"] = "wall_budget"
            if not allowed:
                status = "cancelled"
            elif metrics.get("exhausted"):
                status = metrics["exhausted"]
            elif "storage_bytes" in budget and metrics["bytes"] + size > budget["storage_bytes"]:
                status = metrics["exhausted"] = "storage_budget"
            else:
                status = "published"
                metrics["bytes"] += size
                record.update(result=result, raw_digest=raw_digest)
            record["attempts"][-1].update(status=status, end=time.time())
            record["active"] = None
            save(d, key, record)
            _sample(metrics, -1)
            return


def _recover(d, plans, metrics):
    # 前一個派送程序可能在原子替換案例之後、更新頁面統計之前中止。
    metrics["bytes"] = 0
    for m in plans:
        for seed in m["seeds"]:
            key = _case_id(m, seed)
            record = load(d, key, {})
            if "result" in record:
                metrics["bytes"] += len(encoded(record["result"]))
            elif record.get("active"):
                with locked(d):
                    record = load(d, key)
                    if record.get("active"):
                        record["attempts"][-1].update(status="worker_lost", end=time.time())
                        record["active"] = None
                        save(d, key, record)
            elif record.get("attempts") and record["attempts"][-1]["status"] in ("storage_budget", "wall_budget"):
                metrics["exhausted"] = record["attempts"][-1]["status"]


def run(root, request):
    d = directory(root, request)
    plans = [_read_plan(d, key) for key in request["targets"]]
    first = plans[0]
    batch = first["batch"]
    members = load(d, "members_" + batch, None)
    expected = members if members is not None else first.get("plans", [])
    if sorted(expected) != sorted(request["targets"]) or any(m["batch"] != batch for m in plans):
        raise B3DError("INVALID_ARGUMENT", "請提交同一批的所有試玩計畫。")
    if members and any(digest(m) != members[m["trial_plan_id"]] for m in plans):
        raise B3DError("PLAN_EXPIRED", "試玩計畫已變更。")
    slots = first["estimate"]["slots"]
    if not slots:
        raise B3DError("CAPABILITY_UNAVAILABLE", "記憶體配額不足以啟動一局。")
    b = load(d, first["build_id"], None)
    if b:
        check_build(b)
    elif first["build_id"] != "baseline":
        raise B3DError("PLAN_EXPIRED", "試玩建置紀錄已缺失。")
    verify_files({first["executable"]: first["sha256"]})
    if suite_info(first["suite_id"], first["policy_id"])[1] != first["policy_digest"] or environment() != first["environment"]:
        raise B3DError("PLAN_EXPIRED", "策略或平台已變更。")
    budget = first["budget"]
    with closing(sqlite3.connect(d / (batch + ".sqlite3"), timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as e:
            raise B3DError("REVISION_CONFLICT", "整批計畫已有派送者。") from e
        meter = "metrics_" + batch
        metrics = load(d, meter, None)
        if metrics is None:
            metrics = {"peak": 0, "bytes": 0, "samples": [], "slots": slots}
        metrics["active"] = 0
        metrics.setdefault("deadline", time.time() + budget["max_wall_seconds"])
        deadline = time.monotonic() + min(budget["max_wall_seconds"], metrics["deadline"] - time.time())
        if metrics.get("dispatches") or not members:
            _recover(d, plans, metrics)
        metrics["dispatches"] = metrics.get("dispatches", 0) + 1
        save(d, meter, metrics)
        jobs = ((m, s) for m in plans for s in m["seeds"])
        with ThreadPoolExecutor(max_workers=slots) as pool:
            while page := list(itertools.islice(jobs, min(256, budget.get("page_size", slots*2)))):
                if cancelled(d, request) or metrics.get("exhausted"):
                    break
                futures = [pool.submit(_worker, root, request, d, m, s, deadline, metrics) for m, s in page]
                for future in futures:
                    future.result()
                save(d, meter, metrics)
        items = [_summary(d, m, metrics) for m in plans]
        if cancelled(d, request) and any(i["counts"].get("pending") for i in items):
            total = 0
            for m, item in zip(plans, items):
                pending = item["counts"].get("pending", 0)
                committed = len(m["seeds"]) - pending
                total += committed
                if pending:
                    item.update(target=m["trial_plan_id"], error={"code": "CANCELLED",
                                "details": {"committed": committed, "pending": pending}})
            raise B3DError("PARTIAL" if total else "CANCELLED", "停止新派送，已發布局保留。",
                           {"items": items, "metrics": metrics}, retryable=True)
    return {"items": items, "metrics": metrics}


def _case(d, m, seed, metrics):
    key = _case_id(m, seed)
    record = load(d, key, {"seed": seed, "case_id": key})
    if metrics.get("exhausted") and "result" not in record:
        # 預算用盡後的未定結果由批次狀態推導，不為每個未派發的種子寫入額外證據。
        record["result"] = {"verdict": "inconclusive", "reason": metrics["exhausted"],
                            "missing": ["case_output"]}
    return record


def _summary(d, m, metrics):
    counts, events, ticks, reasons = Counter(), set(), [], Counter()
    for seed in m["seeds"]:
        r = _case(d, m, seed, metrics)
        result = r.get("result", {})
        counts[result.get("verdict", "pending")] += 1
        events.update(result.get("events", []))
        if result.get("verdict") == "pass":
            ticks.append(result["ticks"])
        elif result:
            reasons[result["reason"]] += 1
    expected = set(m["events"])
    return {"trial_id": m["trial_id"], "world_id": m["world_id"], "counts": dict(counts),
            "pass_rate": counts["pass"]/len(m["seeds"]), "arrival_ticks": ticks, "reasons": dict(reasons),
            "coverage": {"events": sorted(events & expected), "denominator": len(expected),
                         "unknown": sorted(events - expected), "visual": "untested"}}


def inspect(root, request):
    d, p = directory(root, request), request["parameters"]
    items = []
    for trial in request["targets"]:
        m = _owner(d, trial)
        start = p.get("cursor", 0)
        end = start + min(256, p.get("limit", 50))
        metrics = load(d, "metrics_" + m["batch"], {})
        item = dict(plan=m, metrics=metrics, world_id=m["world_id"])
        if "fields" not in p or "cases" in p["fields"]:
            item["cases"] = [_case(d, m, s, metrics) for s in m["seeds"][start:end]]
        if "fields" not in p or set(p["fields"]) - item.keys() - {"trial_id"}:
            item.update(_summary(d, m, metrics))
        fields = p.get("fields", item)
        items.append({**{f: item[f] for f in fields if f in item}, "trial_id": trial,
                      "next_cursor": end if end < len(m["seeds"]) else None})
    return {"items": items}


def compare(root, request):
    d = directory(root, request)
    a, b = [_owner(d, key) for key in (request["targets"][0], request["parameters"]["candidate_trial_id"])]
    keys = ["world_id", "suite_id", "policy_id", "policy_digest", "budget", "environment"]
    differences = [key for key in keys if a[key] != b[key]]
    items = []
    for seed in sorted(set(a["seeds"]) | set(b["seeds"])):
        x, y = (load(d, _case_id(m, seed), {}).get("result") for m in (a, b))
        if differences or not x or not y:
            items.append({"seed": seed, "paired": False, "verdict": "inconclusive", "differences": differences})
            continue
        if "states" in x and "states" in y:
            from .m19player import _difference
            first = _difference(x, y)
        else:
            obs = itertools.zip_longest(x.get("observations", []), y.get("observations", []))
            first = next(({"index": i, "before": u, "after": v} for i, (u, v) in enumerate(obs) if u != v), None)
        items.append({"seed": seed, "paired": True, "baseline": x["verdict"], "verdict": y["verdict"],
                      "first_divergence": first, "tick_delta": y.get("ticks", 0)-x.get("ticks", 0)})
    return {"items": items, "eligible": False}
