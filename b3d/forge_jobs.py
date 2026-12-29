"""獨立執行引擎建置及驗證。受理時保存不可變輸入，切換通道不改動舊工作。"""
from __future__ import annotations

from contextlib import closing, contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from uuid import uuid4

from . import B3DError, store

_LEASE = 120
_ACTIVE = ("queued", "running")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, default=str)


@contextmanager
def _db(root):
    with closing(store.connect(root)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS forge_jobs(
            task_id TEXT PRIMARY KEY, operation TEXT NOT NULL, worktree TEXT,
            status TEXT NOT NULL, submitted_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            lease REAL, request TEXT NOT NULL, fingerprint TEXT NOT NULL, idem TEXT UNIQUE,
            retry_of TEXT, cancel_requested INTEGER DEFAULT 0, publishing INTEGER DEFAULT 0,
            result TEXT, error TEXT
        )""")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS forge_writer ON forge_jobs(worktree)
                      WHERE status IN ('queued','running')""")
        yield db


def _lookup(db, task_id):
    row = db.execute("SELECT * FROM forge_jobs WHERE task_id=?", (task_id,)).fetchone()
    if row is None:
        raise B3DError("NOT_FOUND", "找不到引擎任務。", {"task_id": task_id})
    return row


def _describe(row):
    request = json.loads(row["request"])
    out = {k: row[k] for k in ("task_id", "operation", "status", "submitted_at",
                               "updated_at", "retry_of", "worktree") if row[k] is not None}
    out["worker_log"] = str(Path(request["job_dir"]) / "worker.log")
    out["cancel_requested"] = bool(row["cancel_requested"])
    frozen = {k: v for k, v in request.items() if k not in
              ("task_id", "job_dir", "workspace", "request_id", "options")}
    out["input_digest"] = "sha256:" + hashlib.sha256(_json(frozen).encode()).hexdigest()
    if "_test_lock" in request:
        out["locked_build_ids"] = request["_test_lock"]["build_ids"]
    if "_snapshot" in request:
        out["locked_source_digest"] = request["_snapshot"].get("source_digest")
    if row["error"]:
        out["error"] = json.loads(row["error"])
    if row["result"]:
        result = json.loads(row["result"])
        out = {**result, **out, "result": result}
    return out


def _fail(db, task_id, exc):
    error = dict(code=exc.code, message=exc.message, retryable=exc.retryable,
                 details={**exc.details, "task_id": task_id})
    status = "cancelled" if exc.code == "CANCELLED" else "failed"
    db.execute("""UPDATE forge_jobs SET status=?,error=?,lease=NULL,updated_at=?
                  WHERE task_id=? AND status IN ('queued','running')""",
               (status, _json(error), _now(), task_id))


def _expire(db):
    with store.transaction(db):
        for row in db.execute("SELECT task_id FROM forge_jobs WHERE lease<=?", (time.time(),)).fetchall():
            _fail(db, row[0], B3DError("WORKER_LOST", "引擎任務租約到期，重試前請核對建置日誌。"))


def _provider(operation):
    if operation == "engine.build":
        from . import forge_build
        return forge_build
    if operation in ("engine.test", "engine.compare"):
        from . import forge_test
        return forge_test
    raise B3DError("INVALID_ARGUMENT", "未知引擎任務。")


def _launch(root, task_id, directory):
    # 工作程序不需要雲端、Git 或發行憑證。保留已設定的編譯工具及本機引擎。
    keys = {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "USERPROFILE",
            "PATH", "PATHEXT", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "HOME",
            "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "INCLUDE", "LIB",
            "LIBPATH", "VCTOOLSINSTALLDIR", "WINDOWSSDKDIR", "VSINSTALLDIR",
            "B3D_BLENDER", "B3D_WORKER_THREADS", "B3D_VCVARS", "B3D_LIBDIR"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    env.update(TEMP=str(directory), TMP=str(directory), TMPDIR=str(directory), PYTHONUTF8="1")
    for key in ("B3D_BLENDER", "B3D_VCVARS", "B3D_LIBDIR"):
        if env.get(key):
            env[key] = str(Path(env[key]).expanduser().resolve())
    kwargs = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
              if os.name == "nt" else {"start_new_session": True})
    # 不把日誌設為子程序的 OS 標準輸出。Windows 會鎖住該檔直到程序退出。
    child = subprocess.Popen([sys.executable, "-u", "-m", "b3d.forge_jobs", str(root), task_id],
                             cwd=Path(__file__).resolve().parents[1], env=env,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.STDOUT, **kwargs)
    reaper = threading.Thread(target=child.wait, daemon=True)
    reaper.start()
    return reaper


def _prior(db, key, fingerprint):
    if key is None:
        return None
    row = db.execute("SELECT * FROM forge_jobs WHERE idem=?", (key,)).fetchone()
    if row and row["fingerprint"] != fingerprint:
        raise B3DError("IDEMPOTENCY_CONFLICT", "同一冪等鍵已用於其他引擎作業。",
                       {"task_id": row["task_id"]})
    return row


def _submit(root, db, request, retry_of=None):
    opts = request.get("options", {})
    key = None if retry_of else opts.get("idempotency_key")
    data = {k: v for k, v in request.items() if k not in ("request_id", "options", "workspace")}
    fingerprint = hashlib.sha256(_json(data).encode()).hexdigest()
    prior = _prior(db, key, fingerprint)
    if prior:
        return prior
    op = request["operation"]
    task_id = "forge_" + uuid4().hex
    directory = root / ".b3d" / "forge" / "jobs" / task_id
    req = dict(request, options={}, task_id=task_id, job_dir=str(directory))
    if not retry_of:
        req = _provider(op).freeze(root, req)
    req.update(task_id=task_id, job_dir=str(directory))
    tree = None
    if op == "engine.build":
        p = request["parameters"]
        tree = req.get("_snapshot", {}).get("name") or p.get("name") or p.get("engine")
        if not tree:
            raise B3DError("INVALID_ARGUMENT", "需指定建置工作樹。")
        tree = tree.casefold()
    with store.transaction(db):
        prior = _prior(db, key, fingerprint)
        if prior:
            return prior
        existing = db.execute("""SELECT task_id FROM forge_jobs WHERE worktree=?
                              AND status IN ('queued','running')""", (tree,)).fetchone()
        if existing:
            raise B3DError("REVISION_CONFLICT", "同一工作樹已有進行中的建置。",
                           {"task_id": existing[0], "worktree": tree}, retryable=True)
        now = _now()
        directory.mkdir(parents=True, exist_ok=False)
        db.execute("""INSERT INTO forge_jobs(task_id,operation,worktree,status,submitted_at,
                      updated_at,lease,request,fingerprint,idem,retry_of)
                      VALUES(?,?,?,'queued',?,?,?,?,?,?,?)""",
                   (task_id, op, tree, now, now, time.time()+_LEASE, _json(req), fingerprint, key, retry_of))
        queued = _lookup(db, task_id)
    try:
        _launch(root, task_id, directory)
    except OSError as exc:
        _fail(db, task_id, B3DError("WORKER_LOST", str(exc), retryable=True))
        return _lookup(db, task_id)
    return queued


def _list(db, opts):
    limit = opts.get("limit", 50)
    try:
        cursor = int(opts.get("cursor", 2**63-1))
        if not (0 < cursor < 2**63 and type(limit) is int and 0 < limit < 2**63-1):
            raise ValueError
    except (ValueError, TypeError) as exc:
        raise B3DError("INVALID_ARGUMENT", "無效的引擎任務分頁。") from exc
    rows = db.execute("SELECT rowid,* FROM forge_jobs WHERE rowid<? ORDER BY rowid DESC LIMIT ?",
                      (cursor, limit+1)).fetchall()
    return {"items": [_describe(r) for r in rows[:limit]],
            "next_cursor": str(rows[limit-1]["rowid"]) if len(rows) > limit else None}


def dispatch(root: Path, request: dict) -> dict:
    op, params = request["operation"], request["parameters"]
    root = root.resolve()
    opts = request.get("options", {})
    with _db(root) as db:
        _expire(db)
        if op == "engine.jobs":
            return _list(db, opts)
        if op.startswith("task."):
            task_id = params["task_id"]
            row = _lookup(db, task_id)
            if op == "task.get":
                return _describe(row)
            if op == "task.cancel":
                with store.transaction(db):
                    row = _lookup(db, task_id)
                    if row["status"] == "queued":
                        _fail(db, task_id, B3DError("CANCELLED", "已取消待執行工作。"))
                    elif row["status"] == "running":
                        if row["publishing"]:
                            raise B3DError("REVISION_CONFLICT", "任務已進入發布階段，無法再取消。")
                        db.execute("UPDATE forge_jobs SET cancel_requested=1 WHERE task_id=?", (task_id,))
                    return _describe(_lookup(db, task_id))
            if op == "task.retry":
                if row["status"] not in ("cancelled", "failed"):
                    raise B3DError("INVALID_ARGUMENT", "只有失敗或已取消的引擎工作可重試。")
                return _describe(_submit(root, db, json.loads(row["request"]), task_id))
            raise B3DError("INVALID_ARGUMENT", "不支援的引擎工作操作。")
        row = _submit(root, db, request)
        if opts.get("async"):
            return _describe(row)
        while row["status"] in _ACTIVE:
            time.sleep(.15)
            if row["lease"] <= time.time():
                _expire(db)
            row = _lookup(db, row["task_id"])
        info = _describe(row)
        if row["status"] != "succeeded":
            info["error"]["details"]["worker_log"] = info["worker_log"]
            raise B3DError(**info["error"])
        return info


def is_cancelled(root, request):
    task_id = request.get("task_id")
    if not task_id:
        return False
    with _db(root) as db:
        row = _lookup(db, task_id)
        return bool(row["cancel_requested"] or row["status"] != "running" or row["lease"] <= time.time())


def before_publish(root, request):
    """在外部發布前取得最後一次確認。通過後不再接受取消。"""
    task_id = request.get("task_id")
    if not task_id:
        return
    with _db(root) as db, store.transaction(db):
        row = _lookup(db, task_id)
        if row["cancel_requested"]:
            raise B3DError("CANCELLED", "已在發布前取消引擎工作。")
        if row["status"] != "running" or row["lease"] <= time.time():
            raise B3DError("WORKER_LOST", "此工作已失去發布權。")
        db.execute("UPDATE forge_jobs SET publishing=1 WHERE task_id=?", (task_id,))


def _heartbeat(root, task_id, stop):
    with _db(root) as db:
        while not stop.wait(_LEASE / 4):
            now = time.time()
            try:
                if not db.execute("""UPDATE forge_jobs SET lease=?,updated_at=?
                                  WHERE task_id=? AND status='running' AND lease>?""",
                                  (now+_LEASE, _now(), task_id, now)).rowcount:
                    break
            except sqlite3.OperationalError:
                continue


def run(root, task_id):
    with _db(root) as db:
        if not db.execute("""UPDATE forge_jobs SET status='running',updated_at=?
                          WHERE task_id=? AND status='queued' AND lease>?""",
                          (_now(), task_id, time.time())).rowcount:
            return
        request = json.loads(_lookup(db, task_id)["request"])
        stop = threading.Event()
        pulse = threading.Thread(target=_heartbeat, args=(root, task_id, stop), daemon=True)
        pulse.start()
        failure = None
        try:
            with (Path(request["job_dir"]) / "worker.log").open("a", encoding="utf-8", buffering=1) as log:
                with redirect_stdout(log), redirect_stderr(log):
                    print(_now(), task_id, request["operation"], "running")
                    try:
                        result = _json(_provider(request["operation"]).dispatch(root, request))
                        before_publish(root, request)
                        print(_now(), task_id, "succeeded")
                    except Exception:
                        traceback.print_exc()
                        raise
        except Exception as exc:
            failure = exc if isinstance(exc, B3DError) else B3DError(
                "EXECUTION_FAILED", str(exc) or type(exc).__name__)
        finally:
            stop.set()
            pulse.join()
        # 所有工作輸出和心跳連線皆已關閉，才讓其他終端讀到終態。
        if failure is not None:
            _fail(db, task_id, failure)
        else:
            db.execute("""UPDATE forge_jobs SET status='succeeded',result=?,lease=NULL,updated_at=?
                          WHERE task_id=? AND status='running'""", (result, _now(), task_id))


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
