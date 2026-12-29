"""Versioned facade materials and their per-building references."""

from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import re
from uuid import uuid4

from . import B3DError, store


def ensure(db):
    # Do not use executescript: it commits the caller's transaction.
    db.execute("""CREATE TABLE IF NOT EXISTS asset_versions (
        asset_id TEXT, version TEXT, payload TEXT NOT NULL,
        PRIMARY KEY(asset_id,version))""")
    db.execute("""CREATE TABLE IF NOT EXISTS asset_heads (
        asset_id TEXT PRIMARY KEY, version TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS asset_links (
        object_id TEXT PRIMARY KEY, world_id TEXT NOT NULL, asset_id TEXT NOT NULL,
        version TEXT NOT NULL, mode TEXT NOT NULL, override TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS link_world ON asset_links(world_id)")
    db.execute("CREATE INDEX IF NOT EXISTS link_asset ON asset_links(asset_id)")


def _color(value):
    if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise B3DError("INVALID_ARGUMENT", "外牆色請使用 #RRGGBB。")
    return value.lower()


def _version(db, asset_id):
    row = db.execute("SELECT version FROM asset_heads WHERE asset_id=?", (asset_id,)).fetchone()
    if row is None:
        raise B3DError("NOT_FOUND", "找不到材質。", {"asset_id": asset_id})
    return row["version"]


def _payload(db, asset_id, version):
    row = db.execute("SELECT payload FROM asset_versions WHERE asset_id=? AND version=?",
                     (asset_id, version)).fetchone()
    if not row:
        raise B3DError("MISSING_DEPENDENCY", "缺少指定版本的材質。",
                       {"asset_id": asset_id, "version": version})
    return _color(json.loads(row["payload"])["color"])


_LINKS = """SELECT object_id AS target, world_id, asset_id, version, mode, override
            FROM asset_links"""


def snapshot(db, world_id):
    """Fetch only the selected, immutable versions. Never follow heads mid-build."""
    from . import bundle
    bundle.check_world(db, world_id)
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='asset_links'").fetchone():
        return []
    out = []
    for row in db.execute(_LINKS + " WHERE world_id=? ORDER BY object_id", (world_id,)):
        color = _payload(db, row["asset_id"], row["version"])
        out.append({**row, "color": row["override"] or color})
    return out


def validate_plan(db, plan):
    locked = plan["model"].get("bindings", [])
    if locked != snapshot(db, plan["world_id"]):
        raise B3DError("REVISION_CONFLICT", "場景的材質綁定已改變，請重新規劃。",
                       {"world_id": plan["world_id"]})
    if locked:
        objects = {item["id"] for item in plan["model"]["buildings"]}
        missing = [b["target"] for b in locked if b["target"] not in objects]
        if missing:
            raise B3DError("REVISION_CONFLICT", "建築已不存在，請先解除對應綁定。",
                           {"missing_targets": missing})


def _inspect(db, asset_id):
    items, bindings = [], []
    for row in db.execute("""SELECT h.asset_id,h.version,v.payload FROM asset_heads h
            LEFT JOIN asset_versions v USING(asset_id,version)
            WHERE (? IS NULL OR h.asset_id=?) ORDER BY h.asset_id""", (asset_id, asset_id)):
        items.append({"asset_id": row["asset_id"], "version": row["version"],
                      "color": json.loads(row["payload"])["color"] if row["payload"] else None,
                      "missing": row["payload"] is None})
    result = {"items": items, "revision": store.head(db)}
    if asset_id is not None:
        current = _version(db, asset_id)
        for row in db.execute(_LINKS + " WHERE asset_id=? ORDER BY object_id", (asset_id,)):
            try:
                color = _payload(db, asset_id, row["version"])
            except B3DError as exc:
                if exc.code != "MISSING_DEPENDENCY":
                    raise
                color = None
            bindings.append({**row, "color": row["override"] or color, "missing": color is None,
                             "pending": row["mode"] == "tracking" and current != row["version"]})
        versions = [dict(version=row["version"], color=json.loads(row["payload"])["color"])
                    for row in db.execute("SELECT version,payload FROM asset_versions "
                                          "WHERE asset_id=? ORDER BY rowid", (asset_id,))]
        result.update(items[0], bindings=bindings, versions=versions)
    return result


def _check_base(db, request):
    base = request.get("base_revision")
    if base is not None and base != store.head(db):
        raise B3DError("REVISION_CONFLICT", "工作空間版本已更新。", {"actual": store.head(db)})


def _write(db, request, asset_id):
    op, params = request["operation"], request["parameters"]
    color = _color(params.get("color"))
    exists = db.execute("SELECT 1 FROM asset_heads WHERE asset_id=?", (asset_id,)).fetchone()
    if op == "asset.create" and exists:
        raise B3DError("REVISION_CONFLICT", "此資產已存在，請用 asset update。")
    if op == "asset.update" and not exists:
        raise B3DError("NOT_FOUND", "資產不存在。")
    version = "av_" + uuid4().hex
    db.execute("INSERT INTO asset_versions VALUES (?,?,?)",
               (asset_id, version, json.dumps({"color": color})))
    db.execute("INSERT INTO asset_heads VALUES (?,?) ON CONFLICT(asset_id) "
               "DO UPDATE SET version=excluded.version", (asset_id, version))
    store.advance(db, actor=params.get("actor", "cli"), operation=op,
                  details={"asset_id": asset_id, "version": version})
    return _inspect(db, asset_id)


def _candidate(db, request, asset_id):
    op, params = request["operation"], request["parameters"]
    target = params.get("object_id")
    if not isinstance(target, str) or not target:
        raise B3DError("INVALID_ARGUMENT", "需要指定一棟建築的永久 ID。")
    world_id = target.split("/")[0]
    world = store.world(db, world_id)
    if world is None or not any(item["id"] == target for item in world["model"]["buildings"]):
        raise B3DError("NOT_FOUND", "場景沒有指定的建築。", {"target": target})
    latest = _version(db, asset_id)
    current = {b["target"]: b for b in snapshot(db, world_id)}
    binding = current.get(target)
    if op == "asset.link":
        if binding:
            raise B3DError("REVISION_CONFLICT", "該建築已有綁定，請先明確解除。", binding)
        mode = params.get("mode", "fixed")
        if mode not in ("fixed", "tracking"):
            raise B3DError("INVALID_ARGUMENT", "mode 僅支援 fixed 或 tracking。")
        binding = {"target": target, "asset_id": asset_id, "world_id": world_id, "mode": mode,
                   "version": params.get("version", latest), "override": None}
        current[target] = binding
    elif not binding or binding["asset_id"] != asset_id:
        raise B3DError("NOT_FOUND", "該建築未綁定指定資產。")
    elif op == "asset.sync":
        if binding["mode"] != "tracking":
            raise B3DError("INVALID_ARGUMENT", "固定版本不接受追蹤更新。")
        binding["version"] = latest
    elif op == "asset.override":
        value = params.get("color")
        binding["override"] = None if value == "inherit" else _color(value)
    elif op == "asset.unlink":
        del current[target]
    else:
        raise B3DError("CAPABILITY_UNAVAILABLE", "未知資產操作。")
    color = _payload(db, asset_id, binding["version"])
    binding["color"] = binding["override"] or color
    bindings = [current[key] for key in sorted(current)]
    model = {**world["model"], "bindings": bindings}
    plan = {"plan_id": "plan_" + uuid4().hex, "world_id": world_id,
            "world_revision": world["world_revision"], "base_revision": store.head(db),
            "model": model, "source": world["source"], "operation": op,
            "actor": params.get("actor", "cli"), "target": target}
    return plan, world["artifacts"]


def _publish(db, request, plan, artifacts):
    _check_base(db, request)
    world_id, target = plan["world_id"], plan["target"]
    current = store.world(db, world_id)
    if not current or current["world_revision"] != plan["world_revision"]:
        raise B3DError("REVISION_CONFLICT", "材質套用期間世界已更新。", {"world_id": world_id})
    bindings = plan["model"]["bindings"]
    db.execute("DELETE FROM asset_links WHERE object_id=?", (target,))
    for b in bindings:
        if b["target"] == target:
            db.execute("INSERT INTO asset_links VALUES (?,?,?,?,?,?)",
                       (target, world_id, b["asset_id"], b["version"], b["mode"], b["override"]))
    store.save_plan(db, plan)
    world = store.publish(db, plan, artifacts)
    return {**{k: world[k] for k in ("world_id", "scene_id", "revision", "world_revision")},
            "bindings": bindings, "artifacts": artifacts}


def dispatch(root: Path, request: dict) -> dict:
    op = request["operation"]
    if op in ("workspace.import", "workspace.export"):
        from . import bundle
        return bundle.dispatch(root, request)
    targets = request.get("targets", [])
    asset_id = None
    if op != "asset.list":
        if len(targets) != 1 or not isinstance(targets[0], str) or not targets[0].strip():
            raise B3DError("INVALID_ARGUMENT", "請指定單一材質 ID。")
        asset_id = targets[0]
    with closing(store.connect(root)) as db:
        with store.transaction(db):
            ensure(db)
            _check_base(db, request)
            if op in ("asset.list", "asset.inspect"):
                return _inspect(db, asset_id)
            if op in ("asset.create", "asset.update"):
                return _write(db, request, asset_id)
            plan, source = _candidate(db, request, asset_id)
        # Blender never holds the SQLite write lock. Only the final publication
        # changes the reference index and advances the active scene.
        from .assets_render import materialize
        directory = root / ".b3d" / "artifacts" / ("asset_" + uuid4().hex)
        artifacts = materialize(source, plan["model"]["bindings"], directory)
        with store.transaction(db):
            return _publish(db, request, plan, artifacts)
