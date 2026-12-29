"""工作空間。計畫與已發布版本只能新增，main 和各世界的指標可移動。"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from b3d import B3DError


_FILE = Path(".b3d") / "workspace.sqlite3"
_SCHEMA_VERSION = 1
_APPLICATION = 0x42334431  # B3D1
_SCHEMA = (
    """CREATE TABLE revisions (
        revision TEXT PRIMARY KEY,
        parent TEXT REFERENCES revisions,
        world_id TEXT,
        world_revision TEXT UNIQUE,
        plan_id TEXT UNIQUE REFERENCES plans,
        artifacts TEXT,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE workspace (
        singleton INTEGER PRIMARY KEY CHECK (singleton=1),
        workspace_id TEXT NOT NULL,
        name TEXT NOT NULL,
        head TEXT NOT NULL REFERENCES revisions
    )""",
    """CREATE TABLE plans (
        plan_id TEXT PRIMARY KEY,
        base_revision TEXT NOT NULL REFERENCES revisions,
        payload TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""",
    """CREATE TABLE world_heads (
        world_id TEXT PRIMARY KEY,
        world_revision TEXT NOT NULL REFERENCES revisions(world_revision)
    )""",
)


def _encode(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":"))


def _open(file: Path, *, create: bool) -> sqlite3.Connection:
    mode = "rwc" if create else "rw"
    db = sqlite3.connect(file.as_uri() + "?mode=" + mode, timeout=15.0, uri=True,
                         isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _check_schema(db: sqlite3.Connection) -> None:
    if (db.execute("PRAGMA application_id").fetchone()[0] != _APPLICATION
            or db.execute("PRAGMA user_version").fetchone()[0] != _SCHEMA_VERSION):
        raise B3DError("INVALID_ARGUMENT", "此檔案不屬於目前支援的 B3D 工作空間版本。")


@contextmanager
def transaction(db: sqlite3.Connection):
    """只在發布及其他短寫入期間持有寫入鎖，包含呼叫端的任務狀態變更。"""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise


def init(root: Path, name: str) -> dict:
    if not isinstance(name, str) or not name.strip():
        raise B3DError("INVALID_ARGUMENT", "工作空間名稱不可空白。")
    root = Path(root).resolve()
    file = root / _FILE
    file.parent.mkdir(parents=True, exist_ok=True)
    with closing(_open(file, create=True)) as db, transaction(db):
        if not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            for statement in _SCHEMA:
                db.execute(statement)
            db.execute(f"PRAGMA application_id={_APPLICATION}")
            db.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
            first = "rev_" + uuid4().hex
            db.execute("INSERT INTO revisions (revision) VALUES (?)", (first,))
            db.execute("INSERT INTO workspace VALUES (1, ?, ?, ?)",
                       ("ws_" + uuid4().hex, name, first))
        _check_schema(db)
        row = db.execute("SELECT workspace_id, name, head AS revision FROM workspace").fetchone()
        if row["name"] != name:
            raise B3DError("INVALID_ARGUMENT", "此位置已有其他工作空間。",
                           {"path": str(root), "name": row["name"]})
        return {**row, "path": str(root)}


def connect(root: Path) -> sqlite3.Connection:
    root = Path(root).resolve()
    file = root / _FILE
    if not file.is_file():
        raise B3DError("NOT_FOUND", "找不到工作空間，請先執行 b3d workspace init。",
                       {"path": str(root)})
    db = _open(file, create=False)
    try:
        _check_schema(db)
    except BaseException:
        db.close()
        raise
    return db


def head(db: sqlite3.Connection) -> str:
    return db.execute("SELECT head FROM workspace").fetchone()[0]


def advance(db: sqlite3.Connection, *, actor: str, operation: str, details=None) -> str:
    """在領域資料的同一交易中追加協作或資產事件，不改變其他世界的基準。"""
    if not db.in_transaction:
        raise RuntimeError("store.advance 必須在 store.transaction 中執行。")
    if not all(isinstance(s, str) and s.strip() for s in (actor, operation)):
        raise B3DError("INVALID_ARGUMENT", "操作者與操作名稱不可空白。")
    revision = "rev_" + uuid4().hex
    event = {"actor": actor, "operation": operation, "details": details}
    db.execute("INSERT INTO revisions (revision, parent, artifacts) VALUES (?, ?, ?)",
               (revision, head(db), _encode(event)))
    db.execute("UPDATE workspace SET head=?", (revision,))
    return revision


def save_plan(db: sqlite3.Connection, plan: dict) -> None:
    payload = _encode(plan)
    if not db.execute("SELECT 1 FROM revisions WHERE revision=?",
                      (plan["base_revision"],)).fetchone():
        raise B3DError("REVISION_CONFLICT", "找不到此計畫的基準版本。",
                       {"expected": plan["base_revision"], "actual": head(db)})
    try:
        db.execute("INSERT INTO plans (plan_id, base_revision, payload) VALUES (?, ?, ?)",
                   (plan["plan_id"], plan["base_revision"], payload))
    except sqlite3.IntegrityError as exc:
        raise B3DError("REVISION_CONFLICT", "不可覆寫已保存的計畫。",
                       {"plan_id": plan["plan_id"]}) from exc


def plan(db: sqlite3.Connection, plan_id: str) -> dict:
    row = db.execute("SELECT payload FROM plans WHERE plan_id=?", (plan_id,)).fetchone()
    if row is None:
        raise B3DError("NOT_FOUND", "此工作空間沒有指定的計畫。", {"plan_id": plan_id})
    return json.loads(row["payload"])


_CURRENT = """
    SELECT r.revision, r.world_id, r.world_revision, r.artifacts, p.payload
    FROM world_heads h
    JOIN revisions r ON h.world_revision=r.world_revision
    JOIN plans p ON r.plan_id=p.plan_id
"""


def _world(row: sqlite3.Row) -> dict:
    payload = json.loads(row["payload"])
    return {
        "world_id": row["world_id"],
        "world_revision": row["world_revision"],
        "revision": row["revision"],
        "scene_id": row["world_id"] + "_main",
        "source": payload["source"],
        "model": payload["model"],
        "artifacts": json.loads(row["artifacts"]),
        "summary": payload["model"]["summary"],
    }


def world(db: sqlite3.Connection, world_id: str) -> dict | None:
    row = db.execute(_CURRENT + " WHERE h.world_id=?", (world_id,)).fetchone()
    return _world(row) if row else None


def worlds(db: sqlite3.Connection) -> list[dict]:
    return [_world(row) for row in db.execute(_CURRENT + " ORDER BY h.world_id")]


def read_worlds(db: sqlite3.Connection, revision: str, targets: list[str],
                offset: int, limit: int, *, summary_only: bool = False) -> list[dict]:
    """讀取同一分支快照，僅載入本頁的內容。歷史頁從最新祖先還原指標。"""
    bindings = {"revision": revision, "limit": limit, "offset": offset}
    if revision == head(db):
        snapshot = "WITH snapshot AS (SELECT world_id,world_revision FROM world_heads)"
    else:
        if not db.execute("SELECT 1 FROM revisions WHERE revision=?", (revision,)).fetchone():
            raise B3DError("INVALID_ARGUMENT", "頁面版本不屬於此工作空間，請重新查詢。")
        snapshot = """
            WITH RECURSIVE history(rev,depth) AS (
                VALUES(:revision,0) UNION ALL
                SELECT r.parent,h.depth+1 FROM history h JOIN revisions r ON h.rev=r.revision
                WHERE r.parent IS NOT NULL
            ), ranked AS (
                SELECT r.world_id,r.world_revision,
                       row_number() OVER (PARTITION BY r.world_id ORDER BY depth) AS pos
                FROM history h JOIN revisions r ON h.rev=r.revision WHERE r.world_id IS NOT NULL
            ), snapshot AS (SELECT world_id,world_revision FROM ranked WHERE pos=1)
        """
    select = "SELECT world_id,world_revision,world_id AS ord FROM snapshot"
    if targets:
        bindings["targets"] = json.dumps(list(dict.fromkeys(targets)))
        select = """SELECT t.value AS world_id,s.world_revision,t.key AS ord
                    FROM json_each(:targets) t LEFT JOIN snapshot s ON s.world_id=t.value"""
        missing = db.execute(snapshot + " SELECT world_id FROM (" + select +
                             ") WHERE world_revision IS NULL LIMIT 1", bindings).fetchone()
        if missing:
            raise B3DError("NOT_FOUND", "找不到已發布的目標。", {"target": missing[0]})
    payload = "json_extract(p.payload,'$.model.summary')" if summary_only else "p.payload"
    rows = db.execute(snapshot + ", page AS (" + select + """
        ORDER BY ord LIMIT :limit OFFSET :offset)
        SELECT r.world_id,r.world_revision,r.revision,r.artifacts,
        """ + payload + """ AS payload
        FROM page JOIN revisions r ON page.world_revision=r.world_revision
        JOIN plans p ON p.plan_id=r.plan_id ORDER BY page.ord""", bindings)
    if not summary_only:
        return [_world(row) for row in rows]
    return [{"world_id": row["world_id"], "scene_id": row["world_id"] + "_main",
             "world_revision": row["world_revision"], "revision": row["revision"],
             "summary": json.loads(row["payload"]), "artifacts": json.loads(row["artifacts"])}
            for row in rows]


def scene_layers(db, revision, scene_ids):
    """只讀取本頁場景的已提交覆寫。游標指向舊快照時不混入後續編輯。"""
    current = revision == head(db)
    states = {sid: {"fields": {}, "last_edit_revision": None,
                    "pending_conflicts": 0 if current else None} for sid in scene_ids}
    if not states or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='collab_events'").fetchone():
        return states
    args = {"scenes": json.dumps(scene_ids), "revision": revision}
    sql = """SELECT scene_id,payload FROM collab_events
             WHERE scene_id IN (SELECT value FROM json_each(:scenes))"""
    if not current:
        sql = """
            WITH RECURSIVE history(rev) AS (
                VALUES(:revision) UNION ALL
                SELECT r.parent FROM history h JOIN revisions r ON h.rev=r.revision
                WHERE r.parent IS NOT NULL
            )
        """ + sql + " AND json_extract(payload,'$.revision') IN (SELECT rev FROM history)"
    for scene_id, raw in db.execute(sql + " ORDER BY seq", args):
        edit = json.loads(raw)
        state = states[scene_id]
        state["last_edit_revision"] = edit["revision"]
        fields, oid, key = state["fields"], edit["object_id"], edit["field"]
        if edit["after"] == edit["default"]:
            if oid in fields:
                fields[oid].pop(key, None)
                if not fields[oid]:
                    del fields[oid]
        else:
            fields.setdefault(oid, {})[key] = edit["after"]
    if current:
        for scene_id, count in db.execute("""
                SELECT scene_id,count(*) FROM collab_conflicts
                WHERE resolution IS NULL AND scene_id IN (SELECT value FROM json_each(:scenes))
                GROUP BY scene_id""", args):
            states[scene_id]["pending_conflicts"] = count
    return states


def publish(db: sqlite3.Connection, plan: dict, artifacts: dict) -> dict:
    """呼叫端在同一交易寫入任務終態。拒絕過期或經變造的候選。"""
    if not db.in_transaction:
        raise RuntimeError("store.publish 必須在 store.transaction 中執行。")
    plan_id = plan["plan_id"]
    saved = db.execute("SELECT payload FROM plans WHERE plan_id=?", (plan_id,)).fetchone()
    if saved is None:
        raise B3DError("NOT_FOUND", "找不到原始計畫。", {"plan_id": plan_id})
    if saved["payload"] != _encode(plan):
        raise B3DError("REVISION_CONFLICT", "計畫與保存的內容不符。", {"plan_id": plan_id})
    if plan["model"].get("world_tools"):
        from . import world_tool
        world_tool.verify(db, plan["model"])
    conflicts = plan["model"].get("conflicts") or plan.get("conflicts")
    if conflicts:
        raise B3DError("REVISION_CONFLICT", "此計畫仍有未解決的覆寫衝突。",
                       {"plan_id": plan_id, "conflicts": conflicts})

    # 不同世界可以共用舊的工作空間基準。只比較這個世界的版本。
    world_id = plan["world_id"]
    current = db.execute("SELECT world_revision FROM world_heads WHERE world_id=?",
                         (world_id,)).fetchone()
    actual = current[0] if current else None
    if actual != plan["world_revision"]:
        raise B3DError("REVISION_CONFLICT", "世界已變更，請重新規劃。",
                       {"world_id": world_id, "plan_id": plan_id,
                        "expected": plan["world_revision"], "actual": actual})

    from .assets import validate_plan
    from .collab_store import validate_rebuild
    validate_plan(db, plan)
    validate_rebuild(db, plan)

    revision = "rev_" + uuid4().hex
    world_revision = "wr_" + uuid4().hex
    db.execute("""INSERT INTO revisions
                  (revision, parent, world_id, world_revision, plan_id, artifacts)
                  VALUES (?, ?, ?, ?, ?, ?)""",
               (revision, head(db), world_id, world_revision, plan_id, _encode(artifacts)))
    db.execute("""INSERT INTO world_heads VALUES (?, ?)
                  ON CONFLICT(world_id) DO UPDATE SET world_revision=excluded.world_revision""",
               (world_id, world_revision))
    db.execute("UPDATE workspace SET head=?", (revision,))
    return world(db, world_id)
