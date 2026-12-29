"""遊戲工作在獨立程序執行。每個工作空間分支各自保存受理紀錄與結果。"""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import threading
import time
from uuid import uuid4

from . import B3DError, game, store


_LEASE = 120
_ACTIVE = {"queued", "running"}


def _encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _digest(request):
    body = {k: v for k, v in request.items() if k not in ("request_id", "workspace")}
    return hashlib.sha256(_encode(body).encode()).hexdigest()


@contextmanager
def _db(path):
    path.mkdir(parents=True, exist_ok=True)
    file = path / "jobs.sqlite3"
    if file.is_symlink():
        raise B3DError("PERMISSION_DENIED", "遊戲任務庫不可使用連結。")
    with closing(sqlite3.connect(file, isolation_level=None, timeout=15)) as db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS jobs(
            task_id TEXT PRIMARY KEY, request TEXT NOT NULL, digest TEXT NOT NULL,
            idem TEXT UNIQUE, retry_of TEXT UNIQUE, status TEXT NOT NULL, lease REAL,
            submitted_at TEXT DEFAULT CURRENT_TIMESTAMP, updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
            started INTEGER DEFAULT 0, cancel_requested INTEGER DEFAULT 0, result TEXT, error TEXT
        )""")
        yield db


def _get(db, task_id):
    if not re.fullmatch(r"game_[a-f0-9]{32}", task_id):
        raise B3DError("NOT_FOUND", "此分支沒有指定的遊戲任務。", {"task_id": task_id})
    row = db.execute("SELECT * FROM jobs WHERE task_id=?", (task_id,)).fetchone()
    if row is None:
        raise B3DError("NOT_FOUND", "此分支沒有指定的遊戲任務。", {"task_id": task_id})
    return row


def _cancel(path, task_id):
    if not re.fullmatch(r"game_[a-f0-9]{32}", task_id):
        raise B3DError("INVALID_ARGUMENT", "無效的遊戲任務識別碼。")
    try:
        (path / (task_id + ".cancel")).touch(exist_ok=False)
    except FileExistsError:
        pass


def _finish(db, task_id, result=None, error=None):
    status, diagnostic = "succeeded", None
    if error:
        status = {"PARTIAL": "partial", "CANCELLED": "cancelled"}.get(error.code, "failed")
        details = dict(error.details, task_id=task_id)
        # 原生一次回覆所有目標。另存明細後，task.get 才能一致地分頁。
        result = {k: details.pop(k) for k in ("items", "metrics") if k in details}
        errors = [i["error"] for i in result.get("items", []) if "error" in i]
        if status == "cancelled" and any(e["code"] != "CANCELLED" for e in errors):
            status = "failed"
        if any(e.get("details", {}).get("committed", 0) for e in errors):
            status = "partial"
        diagnostic = _encode(dict(code=error.code, message=str(error),
                                  retryable=error.retryable, details=details))
    db.execute("""UPDATE jobs SET status=?,result=?,error=?,lease=NULL,updated_at=CURRENT_TIMESTAMP
                  WHERE task_id=? AND status IN ('queued','running')""",
               (status, _encode(result), diagnostic, task_id))


def _expire(db, path, row):
    if row["status"] in _ACTIVE and row["lease"] <= time.time():
        task_id = row["task_id"]
        _cancel(path, task_id)
        _finish(db, task_id, error=B3DError("WORKER_LOST", "工作程序已失聯，請核對最後提交步。"))
        return _get(db, task_id)
    return row


def _describe(row, options=None):
    options = options or {}
    out = {k: row[k] for k in ("task_id", "status", "submitted_at", "updated_at", "retry_of")
           if row[k] is not None}
    out.update(operation=json.loads(row["request"])["operation"], input_digest=row["digest"],
               cancel_requested=bool(row["cancel_requested"]), next_cursor=None)
    if row["error"]:
        out["error"] = json.loads(row["error"])
    result = json.loads(row["result"] or "{}")
    items = result.get("items", [])
    start = 0
    if "cursor" in options:
        job, _, index = options["cursor"].partition(":")
        if job != row["task_id"] or not index.isascii() or not index.isdigit() or len(index) > 20:
            raise B3DError("INVALID_ARGUMENT", "遊戲任務游標無效。")
        start = int(index)
        if not 0 < start < len(items):
            raise B3DError("INVALID_ARGUMENT", "遊戲任務游標超出範圍。")
    end = start + options.get("limit", len(items))
    if end < len(items):
        out["next_cursor"] = f"{row['task_id']}:{end}"
    if "items" in result:
        result["items"] = items[start:end]
        out["items"] = result["items"]
    if result:
        out["result"] = result
    return out


def _launch(root, branch, task_id):
    flags = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
             if os.name == "nt" else {"start_new_session": True})
    child = subprocess.Popen([sys.executable, "-m", "b3d.game_jobs", str(root), branch, task_id],
                             cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
    threading.Thread(target=child.wait, daemon=True).start()


def _inline_result(job):
    if "error" in job:
        error = job["error"]
        details = {**job.get("result", {}), **error["details"]}
        raise B3DError(error["code"], error["message"], details, error["retryable"])
    return {"status": job["status"], **job.get("result", {}), "task_id": job["task_id"]}


def submit(root, request, retry_of=None, *, inline=False):
    root = root.resolve()
    branch = request.get("branch", "main")
    path = game.data_root(root, branch)
    opts = dict(request.get("options", {}))
    opts.pop("async", None)
    key = None if retry_of else opts.get("idempotency_key")
    frozen = dict(request, workspace=str(root), branch=branch, options=opts)
    digest = _digest(frozen)
    task_id = "game_" + uuid4().hex
    with _db(path) as db:
        with store.transaction(db):
            prior = db.execute("SELECT * FROM jobs WHERE idem=? OR retry_of=?", (key, retry_of)).fetchone()
            if prior:
                if prior["digest"] != digest:
                    raise B3DError("IDEMPOTENCY_CONFLICT", "冪等鍵已用於另一項遊戲工作。",
                                   {"task_id": prior["task_id"]})
                job = _describe(_expire(db, path, prior))
                return _inline_result(job) if inline else job
            db.execute("""INSERT INTO jobs(task_id, request, digest, idem, retry_of, status, lease)
                          VALUES (?, ?, ?, ?, ?, 'queued', ?)""",
                       (task_id, _encode(frozen), digest, key, retry_of, time.time() + _LEASE))
            row = _get(db, task_id)
        if inline:
            run(root, branch, task_id)
            return _inline_result(_describe(_get(db, task_id)))
        try:
            _launch(root, branch, task_id)
        except OSError:
            _finish(db, task_id, error=B3DError("WORKER_LOST", "無法啟動遊戲工作程序。", retryable=True))
            row = _get(db, task_id)
        return _describe(row)


def _retry_views(request, items):
    views = request["parameters"]["views"]
    pending = []
    for item in items:
        if "error" not in item:
            continue
        view = views[item["index"]]
        digest = view.get("snapshot_digest") or item.get("snapshot_digest")
        if not digest:
            raise B3DError("INVALID_ARGUMENT", "尚未固定失敗視角的快照，請核對後另送。")
        pending.append({**view, "snapshot_digest": digest})
    if not pending:
        raise B3DError("INVALID_ARGUMENT", "找不到可重試的失敗視角。")
    request["targets"] = list(dict.fromkeys(v["world_id"] for v in pending))
    request["parameters"]["views"] = pending
    request["parameters"].pop("cancel_indices", None)
    # 另起受理收據，避免原生冪等鍵指回舊批次。重送由 retry_of 去重。
    request["options"].pop("idempotency_key", None)


def _retry(root, row):
    if row["status"] not in {"failed", "cancelled", "partial"}:
        raise B3DError("INVALID_ARGUMENT", "只允許重試未完成的工作。")
    request = json.loads(row["request"])
    if _digest(request) != row["digest"]:
        raise B3DError("EXECUTION_FAILED", "持久化要求已變動，拒絕重試。")
    if request["operation"] == "game.trial.run":
        # 整批鎖與預算不可拆開。試玩派送者依案例的持久化發佈紀錄跳過已完成局。
        if row["status"] == "failed" and json.loads(row["error"])["code"] not in {
                "WORKER_LOST", "EXECUTION_FAILED", "CAPABILITY_UNAVAILABLE"}:
            raise B3DError("INVALID_ARGUMENT", "無可安全重試的試玩案例，請先核對計畫與批次狀態。")
        return submit(root, request, retry_of=row["task_id"])
    if row["started"]:
        # 不自動重送可能已產生效果的工作。部分提交須依實際 tick 產生新請求。
        items = json.loads(row["result"]).get("items", [])
        if request["operation"] == "game.render.capture":
            _retry_views(request, items)
            return submit(root, request, retry_of=row["task_id"])
        retry = []
        requested = set(request.get("targets", []))
        for item in items:
            err = item.get("error", {})
            details = err.get("details", {})
            if details.get("phase") == "queued" or (
                    err.get("code") == "CANCELLED" and details.get("committed") == 0):
                if item.get("target") in requested:
                    retry.append(item["target"])
        if not retry:
            raise B3DError("INVALID_ARGUMENT", "沒有可安全重試的目標，請核對已提交步後另行送出。")
        request["targets"] = retry
        if request["operation"] == "game.asset.compile" and "sources_by_world" in request["parameters"]:
            sources = request["parameters"]["sources_by_world"]
            request["parameters"]["sources_by_world"] = {key: sources[key] for key in retry}
        policy = request["parameters"].get("scheduler", {})
        if "demands" in policy:
            policy["demands"] = {k: v for k, v in policy["demands"].items() if k in retry}
        policy.pop("cancel", None)
    return submit(root, request, retry_of=row["task_id"])


def dispatch(root, request):
    path = game.data_root(root, request.get("branch", "main"))
    task_id = request["parameters"]["task_id"]
    operation = request["operation"]
    with _db(path) as db, store.transaction(db):
        row = _expire(db, path, _get(db, task_id))
        if operation == "task.cancel" and row["status"] in _ACTIVE:
            _cancel(path, task_id)
            db.execute("UPDATE jobs SET cancel_requested=1 WHERE task_id=?", (task_id,))
            if row["status"] == "queued":
                _finish(db, task_id, error=B3DError("CANCELLED", "派送前已取消。"))
            row = _get(db, task_id)
    if operation == "task.retry":
        return _retry(root, row)
    if operation not in {"task.get", "task.cancel"}:
        raise B3DError("INVALID_ARGUMENT", "未知的遊戲工作操作。")
    return _describe(row, request.get("options"))


def _heartbeat(path, task_id, stop):
    with _db(path) as db:
        while not stop.wait(_LEASE / 4):
            now = time.time()
            if not db.execute("""UPDATE jobs SET lease=?, updated_at=CURRENT_TIMESTAMP
                                 WHERE task_id=? AND status='running' AND lease>?""",
                              (now + _LEASE, task_id, now)).rowcount:
                break


def run(root, branch, task_id):
    path = game.data_root(root, branch)
    with _db(path) as db:
        if not db.execute("""UPDATE jobs SET status='running',started=1,updated_at=CURRENT_TIMESTAMP
                             WHERE task_id=? AND status='queued' AND lease>?""",
                          (task_id, time.time())).rowcount:
            return
        row = _get(db, task_id)
        stop = threading.Event()
        heartbeat = threading.Thread(target=_heartbeat, args=(path, task_id, stop), daemon=True)
        heartbeat.start()
        result = error = None
        try:
            from .cli import validate
            request = json.loads(row["request"])
            if _digest(request) != row["digest"]:
                raise B3DError("EXECUTION_FAILED", "持久化要求已變動，拒絕執行。")
            # 常駐宿主在各請求間共用程序。原生層用任務識別碼尋找本次取消旗標。
            request["request_id"] = task_id
            validate(request)
            if request["branch"] != branch or not request["operation"].startswith("game."):
                raise B3DError("INVALID_ARGUMENT", "遊戲任務來源不符。")
            result = game.execute(root, request)
        except B3DError as exc:
            error = exc
        except Exception as exc:
            error = B3DError("EXECUTION_FAILED", str(exc) or type(exc).__name__)
        finally:
            stop.set()
            heartbeat.join()
        with store.transaction(db):
            _expire(db, path, _get(db, task_id))
            _finish(db, task_id, result, error)


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
