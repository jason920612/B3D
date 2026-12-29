"""世界批次。受理、依賴推進及發布沿用工作空間交易，未發布的輸出不加入世界索引。"""
import hashlib
import json
from pathlib import Path
import time
from uuid import uuid4

from . import B3DError, resources, store, tasks
from .batch_graph import normalize


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS batches(
        task_id TEXT PRIMARY KEY REFERENCES tasks, atomic_mode INTEGER NOT NULL,
        snapshot TEXT NOT NULL, digest TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS batch_steps(
        task_id TEXT PRIMARY KEY REFERENCES tasks, batch_id TEXT NOT NULL REFERENCES batches,
        step_id TEXT NOT NULL, spec TEXT NOT NULL, UNIQUE(batch_id,step_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS batch_deps(
        child TEXT REFERENCES batch_steps, upstream TEXT REFERENCES batch_steps,
        PRIMARY KEY(child,upstream))""")
    db.execute("CREATE INDEX IF NOT EXISTS batch_parents ON batch_deps(upstream)")
    # 只在單元狀態改變時推進其批次。程序退出後下一次查詢也能接手。
    db.execute("CREATE TABLE IF NOT EXISTS batch_dirty(batch_id TEXT PRIMARY KEY)")
    db.execute("""CREATE TRIGGER IF NOT EXISTS batch_transition AFTER UPDATE OF status ON tasks
                 WHEN OLD.status!=NEW.status AND NEW.status IN ('staged','succeeded','failed','cancelled')
                 BEGIN INSERT OR IGNORE INTO batch_dirty SELECT batch_id FROM batch_steps
                       WHERE task_id=NEW.task_id; END""")


def _create(db, steps, atomic, key=None, digest=None, prior=None):
    group = "batch_" + uuid4().hex
    now = tasks._now()
    db.execute("""INSERT INTO tasks(task_id,plan_id,world_id,status,submitted_at,updated_at,
                idem,retry_of,units) VALUES(?,'','','running',?,?,?,?,?)""",
               (group, now, now, key, prior, len(steps)))
    db.execute("INSERT INTO batches VALUES (?,?,?,?)", (group, int(atomic), store.head(db), digest or ""))
    ids = {}
    if prior:
        # 重試沿用上次成功的上游結果，不再次提交成功目標。
        ids.update(db.execute("""SELECT s.step_id,s.task_id FROM batch_steps s JOIN tasks t USING(task_id)
                              WHERE s.batch_id=? AND t.status='succeeded'""", (prior,)))
        for row in db.execute("""SELECT u.step_id,u.task_id FROM batch_steps c
                                JOIN batch_deps d ON c.task_id=d.child
                                JOIN batch_steps u ON u.task_id=d.upstream
                                WHERE c.batch_id=? AND u.batch_id!=?""", (prior, prior)):
            ids[row[0]] = row[1]
    for step in steps:
        plan_id = step["plan_id"]
        if step["operation"] == "world.build":
            plan = store.plan(db, plan_id)
            if plan["world_id"] != step["world_id"]:
                raise B3DError("INVALID_ARGUMENT", "世界與計畫不符。", {"step": step["id"]})
            tasks._validate_plan(db, plan)
        child = ids[step["id"]] = "task_" + uuid4().hex
        db.execute("""INSERT INTO tasks(task_id,plan_id,world_id,status,submitted_at,updated_at,units)
                   VALUES(?,?,?,?,?,?,1)""", (child, plan_id, step["world_id"],
                   "waiting" if step["after"] else "queued", now, now))
        db.execute("INSERT INTO batch_steps VALUES (?,?,?,?)", (child, group, step["id"], json.dumps(step)))
        db.executemany("INSERT INTO batch_deps VALUES (?,?)", [(child, ids[k]) for k in step["after"]])
    db.execute("INSERT INTO batch_dirty VALUES (?)", (group,))
    return group


def retry(db, task_id):
    group = db.execute("SELECT * FROM batches WHERE task_id=?", (task_id,)).fetchone()
    steps = []
    for row in db.execute("""SELECT s.spec,t.error FROM batch_steps s JOIN tasks t USING(task_id)
                           WHERE s.batch_id=? AND t.status!='succeeded' ORDER BY s.rowid""", (task_id,)):
        if row["error"] and json.loads(row["error"])["code"] == "REVISION_CONFLICT":
            raise B3DError("REVISION_CONFLICT", "原計畫已失效，請重新規劃。")
        steps.append(json.loads(row["spec"]))
    if not steps:
        raise B3DError("INVALID_ARGUMENT", "批次沒有可重試的單元。")
    return _create(db, steps, group["atomic_mode"], prior=task_id)


def _counts(db, group):
    counts = dict.fromkeys(tasks._STATES, 0)
    for state, total in db.execute("""SELECT t.status,count(*) FROM tasks t JOIN batch_steps s USING(task_id)
                                  WHERE s.batch_id=? GROUP BY t.status""", (group,)):
        counts[state] = total
    counts["discovered"] = sum(counts.values())
    return counts


def describe(db, row, options=None, *, details=True):
    group = row["task_id"]
    info = {k: row[k] for k in ("task_id","status","submitted_at","updated_at","retry_of") if row[k]}
    meta = db.execute("SELECT * FROM batches WHERE task_id=?", (group,)).fetchone()
    counts = _counts(db, group)
    info.update(counts=counts, atomic=bool(meta["atomic_mode"]), base_revision=meta["snapshot"])
    if details:
        limit, start = tasks.page(options, group)
        rows = db.execute("""SELECT t.*,s.step_id,s.spec,s.rowid AS position FROM batch_steps s
                           JOIN tasks t USING(task_id) WHERE s.batch_id=? AND s.rowid>?
                           ORDER BY s.rowid LIMIT ?""", (group, start, limit+1)).fetchall()
        info["items"] = [{**tasks._describe(r), "step_id":r["step_id"],
                         "operation":json.loads(r["spec"])["operation"]} for r in rows[:limit]]
        info["next_cursor"] = f"{group}:{rows[limit-1]['position']}" if len(rows)>limit else None
    return info


def _advance(db, group):
    # 前置步驟失敗時，沿相依鏈標出所有被阻擋的步驟。
    while True:
        blocked = db.execute("""SELECT t.task_id,u.task_id FROM batch_steps s JOIN tasks t USING(task_id)
                 JOIN batch_deps d ON t.task_id=d.child JOIN tasks u ON u.task_id=d.upstream
                 WHERE s.batch_id=? AND t.status='waiting' AND u.status IN ('failed','cancelled')""",
                 (group,)).fetchall()
        if not blocked:
            break
        for child, upstream in blocked:
            tasks._fail(db, child, B3DError("DEPENDENCY_FAILED", "上游步驟未成功。", {"upstream": upstream}))
    db.execute("""UPDATE tasks SET status='queued',updated_at=? WHERE status='waiting'
               AND task_id IN (SELECT task_id FROM batch_steps WHERE batch_id=?)
               AND NOT EXISTS (SELECT 1 FROM batch_deps d JOIN tasks u ON d.upstream=u.task_id
                 WHERE d.child=tasks.task_id AND u.status NOT IN ('succeeded','staged'))""",
               (tasks._now(),group))


def fingerprints(output, capture):
    """固定批次暫存內容。任一來源失聯或變動都不可推進世界指標。"""
    result = {}
    for key in (("path",) if capture else ("blend", "preview")):
        try:
            path = Path(output[key])
            with path.open("rb") as stream:
                size = path.stat().st_size
                if not size:
                    raise ValueError("空檔案")
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise B3DError("EXECUTION_FAILED", "暫存成果缺失或無法驗證。",
                           {"field": key, "path": output.get(key)}, retryable=True) from exc
        result[key] = {"size": size, "sha256": digest}
    return result


def _publish(db, group):
    # 整組驗證、發布及子任務終態在同一主交易內。失敗時先回滾，再記錄失敗原因。
    db.execute("SAVEPOINT batch_publish")
    try:
        for row in db.execute("""SELECT t.*,s.spec FROM batch_steps s JOIN tasks t USING(task_id)
                               WHERE s.batch_id=? ORDER BY s.rowid""", (group,)):
            spec, candidate = json.loads(row["spec"]), json.loads(row["result"])
            capture_step = spec["operation"] == "view.capture"
            output = candidate if capture_step else candidate["artifacts"]
            if fingerprints(output, capture_step) != candidate["checksums"]:
                raise B3DError("EXECUTION_FAILED", "暫存成果與建置時不同，整組未發布。",
                               {"step": spec["id"]}, retryable=True)
            if not capture_step:
                published = store.publish(db, store.plan(db, row["plan_id"]), candidate["artifacts"])
                candidate.update({k:v for k,v in published.items() if k not in ("model","source")})
            else:
                candidate["revision"] = store.world(db, row["world_id"])["revision"]
            db.execute("UPDATE tasks SET status='succeeded',result=?,updated_at=? WHERE task_id=?",
                       (json.dumps(candidate),tasks._now(),row["task_id"]))
    except Exception as exc:
        db.execute("ROLLBACK TO batch_publish")
        if not isinstance(exc, B3DError):
            exc = B3DError("EXECUTION_FAILED", str(exc))
        exc.details["candidate"] = json.loads(row["result"])
        tasks._fail(db, row["task_id"], exc)
        return False
    finally:
        db.execute("RELEASE batch_publish")
    return True


def refresh(db):
    for group, in db.execute("SELECT batch_id FROM batch_dirty").fetchall():
        _advance(db, group)
        counts = _counts(db, group)
        status = "running"
        if not (counts["waiting"] + counts["queued"] + counts["running"]):
            if counts["staged"] == counts["discovered"]:
                if _publish(db, group):
                    status = "succeeded"
                else:
                    counts = _counts(db, group)
            if counts["failed"] or counts["cancelled"]:
                db.execute("""UPDATE tasks SET status='cancelled',updated_at=?,result=NULL WHERE status='staged'
                           AND task_id IN (SELECT task_id FROM batch_steps WHERE batch_id=?)""",
                           (tasks._now(),group))
                status = "partial" if counts["succeeded"] else ("failed" if counts["failed"] else "cancelled")
            else:
                status = "succeeded"
        db.execute("UPDATE tasks SET status=?,updated_at=? WHERE task_id=?", (status,tasks._now(),group))
        db.execute("DELETE FROM batch_dirty WHERE batch_id=?", (group,))


def unit(db, task_id):
    return db.execute("""SELECT s.*,b.atomic_mode FROM batch_steps s JOIN batches b ON s.batch_id=b.task_id
                       WHERE s.task_id=?""", (task_id,)).fetchone()


def capture(db, row, directory):
    from . import engine
    step = json.loads(row["spec"])
    source = db.execute("""SELECT t.result FROM batch_deps d JOIN tasks t ON t.task_id=d.upstream
                        JOIN batch_steps s ON s.task_id=t.task_id WHERE d.child=? AND t.plan_id=?
                        AND json_extract(s.spec,'$.operation')='world.build'""",
                        (row["task_id"], step["plan_id"])).fetchone()
    original = json.loads(source[0])
    artifacts = original["artifacts"]
    output = directory / "capture.png"
    angle = step["parameters"]["angle"]
    engine.capture(Path(artifacts["blend"]), output, angle, expected=artifacts.get("engine"))
    return {"path":str(output), "scene_id":step["targets"][0], "angle":angle,
            "revision":original.get("revision")}


def dispatch(root: Path, request: dict) -> dict:
    if request["operation"].startswith("resource."):
        return resources.dispatch(root, request)
    if request["operation"] != "batch.run":
        raise B3DError("CAPABILITY_UNAVAILABLE", "不支援此批次操作。")
    options = request.get("options", {})
    steps = normalize(request["parameters"].get("steps"))
    atomic = bool(options.get("atomic"))
    digest = hashlib.sha256(json.dumps([steps, atomic, request.get("base_revision")],
                                        sort_keys=True).encode()).hexdigest()
    key = options.get("idempotency_key")
    with tasks._database(root) as db, store.transaction(db):
        prior = db.execute("""SELECT t.task_id,b.digest FROM tasks t LEFT JOIN batches b USING(task_id)
                            WHERE t.idem=?""", (key,)).fetchone()
        if prior:
            if prior["digest"] != digest:
                raise B3DError("IDEMPOTENCY_CONFLICT", "此冪等鍵已用於其他請求。", {"task_id":prior[0]})
            group = prior[0]
        else:
            if "base_revision" in request and request["base_revision"] != store.head(db):
                raise B3DError("REVISION_CONFLICT", "明示基準與工作空間版本不符。")
            group = _create(db, steps, atomic, key, digest)
    while True:
        info = tasks.get(root, group)
        if options.get("async") or info["status"] == "succeeded":
            return info
        if info["status"] not in ("queued", "running"):
            code = {"partial":"PARTIAL","failed":"EXECUTION_FAILED","cancelled":"CANCELLED"}[info["status"]]
            raise B3DError(code, "批次未全部成功，請依任務 ID 查詢明細。", info)
        time.sleep(.2)
