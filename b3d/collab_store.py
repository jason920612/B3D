"""場景覆寫日誌。原始世界不動，已提交的欄位差異按版本順序重播。"""

import json
import math
import re
from contextlib import closing
from uuid import uuid4

from . import B3DError, store


def ensure_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS collab_events (
        seq INTEGER PRIMARY KEY, scene_id TEXT NOT NULL, edit_id TEXT NOT NULL UNIQUE,
        payload TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS collab_conflicts (
        seq INTEGER PRIMARY KEY, scene_id TEXT NOT NULL, conflict_id TEXT NOT NULL UNIQUE,
        payload TEXT NOT NULL, resolution TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS collab_by_scene ON collab_events(scene_id,seq)")
    db.execute("CREATE INDEX IF NOT EXISTS conflicts_by_scene ON collab_conflicts(scene_id,seq)")


def _records(db, scene_id):
    events = [json.loads(row[0]) for row in db.execute(
        "SELECT payload FROM collab_events WHERE scene_id=? ORDER BY seq", (scene_id,))]
    conflicts = [json.loads(row[0]) for row in db.execute(
        "SELECT payload FROM collab_conflicts WHERE scene_id=? AND resolution IS NULL ORDER BY seq",
        (scene_id,))]
    return events, conflicts


def _defaults(model):
    fields = {"camera": {"ortho_scale": 1.0},
              **{home["id"]: {"scale": 1.0, "facade": home["facade"]}
                 for home in model.get("buildings", [])}}
    for item in model.get("bindings", []):
        if item["target"] in fields:
            fields[item["target"]]["facade"] = item["color"]
    return fields


def _overrides(history):
    latest = {}
    for event in history:
        key = event["object_id"], event["field"]
        if event["after"] == event["default"]:
            latest.pop(key, None)
        else:
            latest[key] = event
    return latest


def validate_rebuild(db, plan):
    """在發布交易內拒絕失去目標或共同基準的人工覆寫。"""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='collab_events'").fetchone():
        return
    scene_id = plan["world_id"] + "_main"
    history, pending = _records(db, scene_id)
    if not history and not pending:
        return
    defaults = _defaults(plan["model"])
    bound = {item["target"] for item in plan["model"].get("bindings", [])}
    conflicts = []
    for (oid, field), edit in _overrides(history).items():
        new = defaults.get(oid, {}).get(field)
        if (field == "facade" and oid in bound) or new not in (edit["default"], edit["after"]):
            conflicts.append({"object_id": oid, "field": field, "generated": new,
                              "default": edit["default"], "override": edit["after"]})
    if pending or conflicts:
        raise B3DError("REVISION_CONFLICT", "請先處理場景覆寫與候選衝突。",
                       {"scene_id": scene_id, "conflicts": conflicts + pending})


def _state(db, scene_id):
    world = store.world(db, scene_id[:-5]) if isinstance(scene_id, str) and scene_id.endswith("_main") else None
    if world is None:
        raise B3DError("NOT_FOUND", "找不到已發布的場景。", {"scene_id": scene_id})
    history, conflicts = _records(db, scene_id)
    fields = _defaults(world["model"])
    for (oid, field), edit in _overrides(history).items():
        if oid not in fields:
            raise B3DError("REVISION_CONFLICT", "場景覆寫缺少目標。", {"object_id": oid})
        fields[oid][field] = edit["after"]
    bindings = [{k: item[k] for k in ("target", "asset_id", "version", "color")}
                for item in world["model"].get("bindings", [])]
    return {"scene_id": scene_id, "revision": store.head(db), "world_revision": world["world_revision"],
            "bindings": bindings, "engine": world["artifacts"].get("engine"),
            "fields": fields, "history": history, "conflicts": conflicts,
            "blend": world["artifacts"].get("blend")}, _defaults(world["model"])


def status(root, scene_id):
    with closing(store.connect(root)) as db:
        ensure_schema(db)
        db.execute("BEGIN")
        return _state(db, scene_id)[0]


def _validate(field, value):
    if field == "facade":
        if isinstance(value, str) and value in ("blue", "brick"):
            return value
        if isinstance(value, str) and re.fullmatch("#[0-9a-fA-F]{6}", value):
            return value.upper()
        raise B3DError("INVALID_ARGUMENT", "外牆顏色須為 blue、brick 或 #RRGGBB。")
    if type(value) in (int, float) and 0.001 <= value <= 1000 and math.isfinite(value):
        return float(value)
    raise B3DError("INVALID_ARGUMENT", "倍率須為 0.001 到 1000 的數值。")


def _since(db, state, base):
    """沿父版本找回真實基準。版本字串不排序，不用不相關世界的變動阻擋提交。"""
    if base == state["revision"]:
        return set()
    rows = db.execute("""WITH RECURSIVE chain(revision,parent,world_id) AS (
            SELECT revision,parent,world_id FROM revisions WHERE revision=?
            UNION ALL
            SELECT r.revision,r.parent,r.world_id FROM revisions r
            JOIN chain c ON r.revision=c.parent WHERE c.revision<>?
        ) SELECT revision,world_id FROM chain""", (state["revision"], base)).fetchall()
    recent = {r[0] for r in rows}
    if base not in recent:
        raise B3DError("REVISION_CONFLICT", "協作基準不是目前版本的祖先。", {"base_revision": base})
    if any(r[0] != base and r[1] == state["scene_id"][:-5] for r in rows):
        raise B3DError("REVISION_CONFLICT", "原始世界已重新建置，請重新讀取場景。",
                       {"base_revision": base, "revision": state["revision"]})
    return recent - {base}


def _write(root, scene_id, actor, action, *, base=None, oid=None, field=None, value=None,
           edit_id=None, conflict_id=None, choice=None):
    if not isinstance(actor, str) or not actor.strip():
        raise B3DError("INVALID_ARGUMENT", "請提供操作者標籤。")
    with closing(store.connect(root)) as db, store.transaction(db):
        ensure_schema(db)
        state, defaults = _state(db, scene_id)
        head = state["revision"]
        if action == "undo":
            original = next((e for e in state["history"] if e["edit_id"] == edit_id), None)
            if original is None:
                raise B3DError("NOT_FOUND", "找不到要撤回的編輯。")
            oid, field = original["object_id"], original["field"]
            base, value = original["revision"], original["before"]
        elif action == "resolve":
            pending = next((c for c in state["conflicts"] if c["conflict_id"] == conflict_id), None)
            if pending is None:
                raise B3DError("NOT_FOUND", "找不到此場景的未解決衝突。")
            if choice not in ("current", "proposed"):
                raise B3DError("INVALID_ARGUMENT", "請選擇 current 或 proposed。")
            oid, field = pending["object_id"], pending["field"]
            if choice == "proposed" and pending["current"] != state["fields"][oid][field]:
                raise B3DError("REVISION_CONFLICT", "衝突發生後該欄位再次改變，須重新檢視。",
                               {"conflict_id": conflict_id, "current": state["fields"][oid][field]})
            value = pending["proposed"] if choice == "proposed" else state["fields"][oid][field]
            base = head
        if not isinstance(oid, str) or oid not in defaults:
            raise B3DError("NOT_FOUND", "找不到可編輯的物件。", {"object_id": oid})
        if not isinstance(field, str) or field not in defaults[oid]:
            raise B3DError("INVALID_ARGUMENT", "此物件無法同步所選欄位。", {"field": field})
        if field == "facade" and any(b["target"] == oid for b in state["bindings"]):
            raise B3DError("INVALID_ARGUMENT", "外牆已綁定共用資產，請使用 asset.override。",
                           {"object_id": oid, "operation": "asset.override"})
        value = _validate(field, value)
        if base is None:
            base = head
        if not isinstance(base, str):
            raise B3DError("INVALID_ARGUMENT", "基準版本必須是字串。")
        recent = _since(db, state, base)
        changed = [e for e in state["history"] if e["revision"] in recent
                   and e["object_id"] == oid and e["field"] == field]
        current = state["fields"][oid][field]
        info = {"scene_id": scene_id, "world_revision": state["world_revision"],
                "actor": actor, "object_id": oid, "field": field, "parent": head,
                "base_revision": base, "action": action}
        if changed and (current != value or action == "undo"):
            candidate = dict(info, conflict_id="conflict_" + uuid4().hex,
                             base=changed[0]["before"], current=current, proposed=value,
                             current_actor=changed[-1]["actor"], current_edit_id=changed[-1]["edit_id"])
            db.execute("INSERT INTO collab_conflicts(scene_id,conflict_id,payload) VALUES (?,?,?)",
                       (scene_id, candidate["conflict_id"], json.dumps(candidate)))
        else:
            event = dict(info, edit_id="edit_" + uuid4().hex, before=current, after=value,
                         default=defaults[oid][field])
            if action == "resolve":
                event.update(conflict_id=conflict_id, choice=choice)
                db.execute("UPDATE collab_conflicts SET resolution=? WHERE conflict_id=?",
                           (event["edit_id"], conflict_id))
            if action == "undo":
                event["undo_of"] = edit_id
            event["revision"] = store.advance(db, actor=actor, operation="collab." + action, details=event)
            db.execute("INSERT INTO collab_events(scene_id,edit_id,payload) VALUES (?,?,?)",
                       (scene_id, event["edit_id"], json.dumps(event)))
            return event
    # 必須先提交候選，才能向呼叫者回報失敗。
    raise B3DError("REVISION_CONFLICT", "欄位已由他人修改，兩份候選均已保留。", candidate)


def edit(root, scene_id, actor, base_revision, object_id, field, value):
    return _write(root, scene_id, actor, "edit", base=base_revision, oid=object_id, field=field, value=value)


def undo(root, scene_id, actor, edit_id):
    return _write(root, scene_id, actor, "undo", edit_id=edit_id)


def resolve(root, scene_id, actor, conflict_id, choice):
    return _write(root, scene_id, actor, "resolve", conflict_id=conflict_id, choice=choice)
