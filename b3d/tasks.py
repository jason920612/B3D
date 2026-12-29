"""單機工作空間任務。失聯接手沿用任務 ID，以嘗試序號隔離租約和輸出。"""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from uuid import uuid4

from . import B3DError, store, resources, batch


_LEASE = 60
_STATES = ("queued", "running", "succeeded", "failed", "cancelled", "staged", "waiting", "partial")


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@contextmanager
def _database(root):
    with closing(store.connect(root)) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS tasks(
                task_id TEXT PRIMARY KEY, plan_id TEXT NOT NULL, world_id TEXT NOT NULL,
                status TEXT NOT NULL, submitted_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                idem TEXT UNIQUE, retry_of TEXT, units INTEGER NOT NULL, lease REAL,
                result TEXT, error TEXT
            )""")
        db.execute("CREATE INDEX IF NOT EXISTS queue_status ON tasks(status)")
        db.execute("CREATE INDEX IF NOT EXISTS queue_lease ON tasks(lease) WHERE lease IS NOT NULL")
        db.execute("""CREATE TABLE IF NOT EXISTS task_recovery(
            task_id TEXT PRIMARY KEY REFERENCES tasks, attempt INTEGER NOT NULL DEFAULT 0
        )""")
        resources.ensure(db)
        batch.ensure(db)
        yield db


def _lookup(db, task_id):
    row = db.execute("SELECT * FROM tasks WHERE task_id=?", (task_id,)).fetchone()
    if row is None:
        raise B3DError("NOT_FOUND", "找不到任務。", {"task_id": task_id})
    return row


def _describe(row):
    info = {k: row[k] for k in ("task_id", "plan_id", "world_id", "status",
                               "submitted_at", "updated_at", "retry_of") if row[k] is not None}
    if row["status"] == "staged" and row["idem"] is not None:
        info["status"] = "running"  # 單世界候選尚未發布，外部仍應繼續輪詢。
    counts = dict.fromkeys(_STATES, 0)
    counts["discovered"] = counts[info["status"]] = row["units"]
    info["counts"] = counts
    if row["error"]:
        info["error"] = json.loads(row["error"])
    if row["result"] and row["status"] == "succeeded":
        info["result"] = json.loads(row["result"])
        info.update(info["result"])
    return info


def _fail(db, task_id, exc):
    error = dict(code=exc.code, message=exc.message, retryable=exc.retryable,
                 details={**exc.details, "task_id": task_id})
    db.execute("""UPDATE tasks SET status='failed', lease=NULL, error=?, updated_at=?
                  WHERE task_id=? AND status IN ('queued','waiting','staged','running')""",
               (json.dumps(error, default=str), _now(), task_id))


def _launch(root, task_id, attempt=0):
    kwargs = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
              if os.name == "nt" else {"start_new_session": True})
    env = os.environ.copy()
    with closing(store.connect(root)) as db:
        env["B3D_WORKER_THREADS"] = str(resources.budget(db, root)["worker_threads"])
    if env.get("B3D_BLENDER"):
        env["B3D_BLENDER"] = str(Path(env["B3D_BLENDER"]).expanduser().resolve())
    child = subprocess.Popen([sys.executable, "-m", "b3d.worker", str(root.resolve()), task_id, str(attempt)],
                             cwd=Path(__file__).resolve().parents[1], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, **kwargs)
    # 常駐呼叫端須回收子程序，短命 CLI 不必等待建置完成。
    threading.Thread(target=child.wait, daemon=True).start()


def _attempt(db, task_id):
    row = db.execute("SELECT attempt FROM task_recovery WHERE task_id=?", (task_id,)).fetchone()
    return row[0] if row else 0


def _finish_candidate(db, row):
    """對已完成建置的單世界候選再次核對內容，發布和任務終態同時提交。"""
    task_id = row["task_id"]
    db.execute("SAVEPOINT world_publish")
    try:
        candidate = json.loads(row["result"])
        artifacts = candidate["artifacts"]
        if batch.fingerprints(artifacts, False) != candidate["checksums"]:
            raise B3DError("EXECUTION_FAILED", "暫存成果已變動，無法發布。", retryable=True)
        world = store.publish(db, store.plan(db, row["plan_id"]), artifacts)
        result = {k:v for k,v in world.items() if k not in ("source","model")}
        db.execute("""UPDATE tasks SET status='succeeded',result=?,updated_at=?
                      WHERE task_id=?""", (json.dumps(result), _now(), task_id))
    except Exception as exc:
        db.execute("ROLLBACK TO world_publish")
        if not isinstance(exc, B3DError):
            exc = B3DError("EXECUTION_FAILED", str(exc))
        if exc.code == "REVISION_CONFLICT":
            exc.details["candidate"] = artifacts
        _fail(db, task_id, exc)
    finally:
        db.execute("RELEASE world_publish")


def _pump(root, db):
    """先持久化派送權。僅帶冪等鍵的單一世界可在失聯時自動重派一次。"""
    if not db.execute("""SELECT 1 FROM tasks WHERE status='queued' OR lease<=?
                      OR (status='staged' AND idem IS NOT NULL)
                      UNION ALL SELECT 1 FROM batch_dirty LIMIT 1""",
                      (time.time(),)).fetchone():
        return
    with store.transaction(db):
        now = time.time()
        for row in db.execute("SELECT * FROM tasks WHERE status='staged' AND idem IS NOT NULL").fetchall():
            _finish_candidate(db, row)
        expired = db.execute("SELECT task_id,status FROM tasks WHERE lease<=?", (now,)).fetchall()
        for row in expired:
            if row["status"] == "running" and db.execute(
                "UPDATE task_recovery SET attempt=1 WHERE task_id=? AND attempt=0",
                (row["task_id"],)
            ).rowcount:
                db.execute("UPDATE tasks SET status='queued',lease=NULL,updated_at=? WHERE task_id=?",
                           (_now(), row["task_id"]))
                continue
            _fail(db, row["task_id"], B3DError("WORKER_LOST", "工作程序租約已失效。", retryable=True))
        db.execute("UPDATE tasks SET lease=NULL WHERE lease<=?", (now,))
        batch.refresh(db)
        budget = resources.budget(db,root)
        if not budget["slots"] and not budget["active"]:
            for row in db.execute("SELECT task_id FROM tasks WHERE status='queued'").fetchall():
                _fail(db,row[0],B3DError("RESOURCE_EXHAUSTED","本機資源不足，請調整預算後重試。",
                                        {"reason":budget["reason"]},retryable=True))
            batch.refresh(db)
        rows = db.execute("""SELECT t.task_id,r.attempt FROM tasks t LEFT JOIN task_recovery r USING(task_id)
                             WHERE t.status='queued' ORDER BY t.rowid LIMIT ?""",
                          (budget["available_slots"],)).fetchall()
        for row in rows:
            db.execute("UPDATE tasks SET status='running', lease=?, updated_at=? WHERE task_id=?",
                       (now + _LEASE, _now(), row["task_id"]))
    for row in rows:
        try:
            if row["attempt"]:
                _launch(root, row["task_id"], row["attempt"])
            else:
                _launch(root, row["task_id"])
        except OSError as exc:
            with store.transaction(db):
                if _owns(db, row["task_id"], row["attempt"] or 0):
                    _fail(db, row["task_id"], B3DError("WORKER_LOST", str(exc), retryable=True))


def _validate_plan(db, plan):
    from . import assets
    assets.validate_plan(db,plan)
    if plan["model"].get("world_tools"):
        from . import world_tool
        world_tool.verify(db, plan["model"])
    conflicts = plan["model"].get("conflicts") or plan.get("conflicts")
    if conflicts:
        raise B3DError("REVISION_CONFLICT", "須先解決覆寫衝突。", {"conflicts": conflicts})
    current = store.world(db, plan["world_id"])
    actual = current["world_revision"] if current else None
    if actual != plan["world_revision"]:
        raise B3DError("REVISION_CONFLICT", "世界已更新，請重新規劃。",
                       {"expected": plan["world_revision"], "actual": actual,
                        "world_id": plan["world_id"]})


def _enqueue(db, plan_id, key=None, parent=None):
    # M1 的唯一操作是依不可變 plan_id 原子建置單一世界。
    if key is not None:
        prior = db.execute("SELECT * FROM tasks WHERE idem=?", (key,)).fetchone()
        if prior:
            if prior["plan_id"] != plan_id:
                raise B3DError("IDEMPOTENCY_CONFLICT", "此冪等鍵已用於其他計畫。",
                               {"task_id": prior["task_id"]})
            return prior
    plan = store.plan(db, plan_id)
    _validate_plan(db, plan)
    task_id = "task_" + uuid4().hex
    now = _now()
    units = sum(len(plan["model"]["tiles"]) if node["scope"] == "tile" else 1
                for node in plan["source"].get("nodes", [])) or 1
    db.execute("""INSERT INTO tasks(task_id,plan_id,world_id,status,submitted_at,updated_at,
                  idem,retry_of,units) VALUES(?,?,?,'queued',?,?,?,?,?)""",
               (task_id, plan_id, plan["world_id"], now, now, key, parent, units))
    if key is not None:
        db.execute("INSERT INTO task_recovery(task_id) VALUES(?)", (task_id,))
    return _lookup(db, task_id)


def submit(root: Path, plan_id: str, options: dict) -> dict:
    with _database(root) as db:
        with store.transaction(db):
            row = _enqueue(db, plan_id, options.get("idempotency_key"))
        _pump(root, db)
        row = _lookup(db, row["task_id"])
        if options.get("async"):
            return _describe(row)
        while row["status"] in ("queued", "running", "staged"):
            time.sleep(0.2)
            _pump(root, db)
            row = _lookup(db, row["task_id"])
        info = _describe(row)
        if "error" in info:
            raise B3DError(**info["error"])
        if row["status"] == "cancelled":
            raise B3DError("CANCELLED", "任務已取消。", {"task_id": row["task_id"]})
        return info


def page(options, kind):
    options = options or {}
    limit = options.get("limit",50)
    cursor = options.get("cursor")
    if type(limit) != int or not (0 < limit < 2**63-1):
        raise B3DError("INVALID_ARGUMENT","limit 必須為正整數。")
    if cursor is None:
        return limit,0
    prefix,_,value = str(cursor).partition(":")
    if prefix != kind or not value.isascii() or not value.isdigit() or len(value)>19 or int(value)>=2**63:
        raise B3DError("INVALID_ARGUMENT","游標不屬於此任務或清單。")
    return limit,int(value)


def get(root: Path, task_id: str, options=None) -> dict:
    with _database(root) as db:
        _pump(root, db)
        db.execute("BEGIN")
        row = _lookup(db, task_id)
        if task_id.startswith("batch_"):
            return batch.describe(db,row,options)
        return _describe(row)


def list_tasks(root: Path, options=None) -> dict:
    limit,before = page(options,"tasks")
    with _database(root) as db:
        _pump(root, db)
        db.execute("BEGIN")
        rows = db.execute("""SELECT t.*,t.rowid AS position FROM tasks t WHERE t.rowid<?
                          AND NOT EXISTS (SELECT 1 FROM batch_steps s WHERE s.task_id=t.task_id)
                          ORDER BY t.rowid DESC LIMIT ?""", (before or 2**63-1,limit+1)).fetchall()
        items = [batch.describe(db,row,details=False) if row["task_id"].startswith("batch_")
                 else _describe(row) for row in rows[:limit]]
        return {"items":items, "next_cursor":f"tasks:{rows[limit-1]['position']}" if len(rows)>limit else None}


def _directory(root, task_id, attempt=0):
    name = f"{task_id}.{attempt}" if attempt else task_id
    return root.resolve() / ".b3d" / "artifacts" / name


def cancel(root: Path, task_id: str) -> dict:
    with _database(root) as db:
        with store.transaction(db):
            _lookup(db,task_id)
            if batch.unit(db,task_id):
                raise B3DError("INVALID_ARGUMENT","請以批次 ID 取消整組剩餘工作。")
            running = []
            targets = [r[0] for r in db.execute("SELECT task_id FROM batch_steps WHERE batch_id=?", (task_id,))]
            for target in targets or [task_id]:
                row = _lookup(db,target)
                if row["lease"] is not None:
                    running.append((target, _attempt(db,target)))
                db.execute("""UPDATE tasks SET status='cancelled',updated_at=?,result=NULL
                          WHERE task_id=? AND status IN ('queued','running','waiting','staged')""",
                           (_now(),target))
            batch.refresh(db)
        for target, attempt in running:
            try:
                (_directory(root,target,attempt) / ".cancel").touch()
            except OSError:
                pass
    return get(root,task_id)


def retry(root: Path, task_id: str) -> dict:
    with _database(root) as db:
        _pump(root, db)
        with store.transaction(db):
            prior = _lookup(db, task_id)
            if prior["status"] not in ("cancelled", "failed", "partial") or batch.unit(db,task_id):
                raise B3DError("INVALID_ARGUMENT", "請指定未成功的任務或批次 ID。")
            if task_id.startswith("batch_"):
                new_id = batch.retry(db,task_id)
            else:
                new_id = _enqueue(db, prior["plan_id"], parent=task_id)["task_id"]
    return get(root,new_id)


def _heartbeat(root, task_id, stop, attempt):
    with _database(root) as db:
        while not stop.wait(_LEASE / 4):
            now = time.time()
            changed = db.execute("""UPDATE tasks SET lease=? WHERE task_id=?
                                    AND status='running' AND lease>?
                                    AND COALESCE((SELECT attempt FROM task_recovery WHERE task_id=?),0)=?""",
                                 (now + _LEASE, task_id, now, task_id, attempt)).rowcount
            if not changed:
                return


def _owns(db, task_id, attempt=0):
    row = _lookup(db, task_id)
    return (row["status"] == "running" and row["lease"] > time.time()
            and _attempt(db,task_id) == attempt)


def run(root: Path, task_id: str, attempt=0):
    """工作程序入口。Blender 運算期間不持有 SQLite 寫入鎖。"""
    with _database(root) as db:
        stop = threading.Event()
        heartbeat = threading.Thread(target=_heartbeat, args=(root, task_id, stop, attempt), daemon=True)
        heartbeat.start()
        artifacts = None
        try:
            from . import engine
            if not _owns(db, task_id, attempt):
                return
            task = _lookup(db, task_id)
            plan = store.plan(db, task["plan_id"])
            unit = batch.unit(db,task_id)
            capture = unit and json.loads(unit["spec"])["operation"] == "view.capture"
            if not capture:
                _validate_plan(db, plan)
            directory = _directory(root, task_id, attempt)
            directory.mkdir(parents=True, exist_ok=False)
            if not _owns(db, task_id, attempt):
                return
            # 派送程序自行解析工作空間，使用已受理計畫或上游產物的引擎鎖。
            with engine.workspace(root):
                artifacts = batch.capture(db,unit,directory) if capture else engine.build(plan["model"],directory)
            # 引擎產生的原生檔與預覽可先登記候選，工作程序退出後仍可接續發布。
            durable = not unit and task["idem"] is not None and artifacts.get("engine")
            staged = durable or (unit and unit["atomic_mode"])
            if staged:
                checksums = batch.fingerprints(artifacts, capture)
            with store.transaction(db):
                if not _owns(db, task_id, attempt):
                    return
                if capture:
                    result = artifacts
                elif staged:
                    result = {"artifacts":artifacts}
                else:
                    world = store.publish(db, plan, artifacts)
                    result = {k:v for k,v in world.items() if k not in ("source","model")}
                if staged:
                    result["checksums"] = checksums
                db.execute("""UPDATE tasks SET status=?,result=?,updated_at=?,lease=NULL WHERE task_id=?""",
                           ("staged" if staged else "succeeded",json.dumps(result),_now(),task_id))
                if unit:
                    batch.refresh(db)
        except Exception as exc:
            if not isinstance(exc, B3DError):
                exc = B3DError("EXECUTION_FAILED", str(exc))
            if artifacts and exc.code == "REVISION_CONFLICT":
                exc.details["candidate"] = artifacts
            with store.transaction(db):
                if _owns(db, task_id, attempt):
                    _fail(db, task_id, exc)
        finally:
            stop.set()
            heartbeat.join()
            db.execute("""UPDATE tasks SET lease=NULL WHERE task_id=? AND status='cancelled'
                          AND COALESCE((SELECT attempt FROM task_recovery WHERE task_id=?),0)=?""",
                       (task_id,task_id,attempt))
            _pump(root, db)
