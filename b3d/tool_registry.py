"""工作空間內的不可變工具版本與原子啟用指標。

呼叫端在登錄前驗證 DSL。登錄只儲存資料，不執行程式。每個根工具各自
固定直接、間接依賴，其他工具的升級不會改動已取得的執行快照。
"""
import hashlib
import json
from contextlib import closing
from pathlib import Path

from . import B3DError, store

_PERMISSIONS = frozenset({"input.read", "output.stage"})
_CAPABILITIES = frozenset({"mesh.create"})


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":"))


def _digest(data):
    return "sha256:" + hashlib.sha256(_json(data).encode("utf-8")).hexdigest()


def _registered(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                           "AND name='tool_packages'").fetchone())


def _spec(db, spec):
    if not isinstance(spec, str) or not spec.strip() or spec.count("@") > 1:
        raise B3DError("INVALID_ARGUMENT", "工具名稱應為 id 或 id@version。")
    name, sep, version = spec.partition("@")
    if not name or (sep and not version):
        raise B3DError("INVALID_ARGUMENT", "工具名稱應為 id 或 id@version。")
    if not _registered(db):
        raise B3DError("NOT_FOUND", "工作空間尚未登錄工具。", {"spec": spec})
    current = db.execute("SELECT version,lock_json FROM tool_active WHERE id=?",
                         (name,)).fetchone()
    if not sep:
        if current:
            version = current["version"]
        else:
            candidates = db.execute("SELECT version FROM tool_packages WHERE id=?",
                                    (name,)).fetchall()
            if not candidates:
                raise B3DError("NOT_FOUND", "尚未登錄此工具。", {"spec": spec})
            if len(candidates) > 1:
                raise B3DError("INVALID_ARGUMENT", "有多個版本，請指定 id@version。",
                               {"spec": spec, "versions": sorted(r[0] for r in candidates)})
            version = candidates[0][0]
    return name, version, current


def _read(db, name, version, path):
    row = db.execute("SELECT digest,manifest FROM tool_packages WHERE id=? AND version=?",
                     (name, version)).fetchone()
    if row is None:
        raise B3DError("NOT_FOUND" if len(path) == 1 else "MISSING_DEPENDENCY",
                       "找不到已登錄的指定工具版本。", {"path": path})
    try:
        manifest = json.loads(row["manifest"])
        if not isinstance(manifest, dict) or manifest.get("id") != name or (
                manifest.get("version") != version or _digest(manifest) != row["digest"]):
            raise ValueError
    except (ValueError, TypeError, RecursionError) as exc:
        raise B3DError("REVISION_CONFLICT", "工具清單與登錄摘要不符。",
                       {"path": path}) from exc
    return manifest, row["digest"]


def _lock(db, name, version):
    packages, required, capabilities = {}, set(), set()
    # 後序事件移出目前路徑。共用的相依節點只載入一次。
    stack, visiting, path = [(name, version, False)], set(), []
    while stack:
        key, ver, leaving = stack.pop()
        if leaving:
            visiting.remove(key)
            path.pop()
            continue
        spec = f"{key}@{ver}"
        if key in visiting:
            raise B3DError("INVALID_ARGUMENT", "工具相依關係形成循環。",
                           {"path": path + [spec]})
        if key in packages:
            if packages[key]["version"] != ver:
                raise B3DError("REVISION_CONFLICT", "同一工具的相依版本不相容。",
                               {"path": path + [spec], "locked": packages[key]["version"]})
            continue
        path.append(spec)
        visiting.add(key)
        manifest, digest = _read(db, key, ver, path)
        deps = manifest.get("requires", {})
        packages[key] = {"version": ver, "digest": digest}
        required.update(manifest.get("permissions", []))
        capabilities.update(deps.get("capabilities", []))
        stack.append((key, ver, True))
        for child, pin in sorted(deps.get("packages", {}).items(), reverse=True):
            stack.append((child, pin, False))
    lock = {"spec": f"{name}@{version}", "packages": packages,
            "permissions": sorted(required), "capabilities": sorted(capabilities)}
    lock["digest"] = _digest(lock)
    return lock


def _check(lock):
    denied = sorted(set(lock["permissions"]) - _PERMISSIONS)
    if denied:
        raise B3DError("PERMISSION_DENIED", "目前執行環境未授權工具所需權限。",
                       {"spec": lock["spec"], "denied": denied})
    missing = sorted(set(lock["capabilities"]) - _CAPABILITIES)
    if missing:
        raise B3DError("CAPABILITY_UNAVAILABLE", "缺少工具所需能力。",
                       {"spec": lock["spec"], "missing": missing})


def _info(name, version, digest, current):
    return {"id": name, "version": version, "spec": f"{name}@{version}",
            "digest": digest, "active": current == version}


def ensure_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS tool_packages (
        id TEXT NOT NULL, version TEXT NOT NULL, digest TEXT NOT NULL,
        manifest TEXT NOT NULL, PRIMARY KEY(id,version))""")
    db.execute("""CREATE TABLE IF NOT EXISTS tool_active (
        id TEXT PRIMARY KEY, version TEXT NOT NULL, lock_json TEXT NOT NULL,
        FOREIGN KEY(id,version) REFERENCES tool_packages(id,version))""")


def verify(db):
    """在還原交易內檢查攜入的資料，工具僅以宣告式資料接受驗證。"""
    from .tool_runtime import validate

    for name, version in db.execute("SELECT id,version FROM tool_packages"):
        manifest, _ = _read(db, name, version, [f"{name}@{version}"])
        validate(manifest)
    for name, version, raw in db.execute("SELECT id,version,lock_json FROM tool_active"):
        lock = _lock(db, name, version)
        _check(lock)
        if raw != _json(lock):
            raise B3DError("REVISION_CONFLICT", "攜入的工具依賴鎖不符。",
                           {"spec": lock["spec"]})


def _base(db, expected):
    current = store.head(db)
    if expected is not None and expected != current:
        raise B3DError("REVISION_CONFLICT", "工作空間已變更，請重新規劃。",
                       {"expected": expected, "actual": current})
    return current


def register(root: Path, manifest: dict, *, base_revision=None) -> dict:
    name, version = manifest["id"], manifest["version"]
    payload, digest = _json(manifest), _digest(manifest)
    with closing(store.connect(root)) as db, store.transaction(db):
        _base(db, base_revision)
        ensure_schema(db)
        existing = db.execute("SELECT digest,manifest FROM tool_packages "
                              "WHERE id=? AND version=?", (name, version)).fetchone()
        if existing is not None and tuple(existing) != (digest, payload):
            raise B3DError("REVISION_CONFLICT", "已登錄版本不可變更，請提高版本號。",
                           {"spec": f"{name}@{version}", "existing": existing["digest"],
                            "candidate": digest})
        current = db.execute("SELECT version FROM tool_active WHERE id=?", (name,)).fetchone()
        info = _info(name, version, digest, current[0] if current else None)
        if existing is None:
            db.execute("INSERT INTO tool_packages VALUES (?,?,?,?)",
                       (name, version, digest, payload))
            store.advance(db, actor="local", operation="tool.register", details=info)
        return {**info, "revision": store.head(db), "created": existing is None}


def install(root: Path, spec: str, *, plan=False, base_revision=None) -> dict:
    with closing(store.connect(root)) as db, store.transaction(db):
        before = _base(db, base_revision)
        name, version, current = _spec(db, spec)
        lock = _lock(db, name, version)
        previous = current["version"] if current else None
        old = json.loads(current["lock_json"]) if current else {}
        info = _info(name, version, lock["packages"][name]["digest"], previous)
        if info["active"] and old != lock:
            raise B3DError("REVISION_CONFLICT", "已啟用版本與原鎖不一致。",
                           {"spec": info["spec"]})
        if not plan:
            _check(lock)
            if not info["active"]:
                db.execute("""INSERT INTO tool_active VALUES (?,?,?)
                              ON CONFLICT(id) DO UPDATE SET
                              version=excluded.version,lock_json=excluded.lock_json""",
                           (name, version, _json(lock)))
                store.advance(db, actor="local", operation="tool.install",
                              details={"previous": previous, "lock": lock})
                info["active"] = True
        required = set(lock["permissions"])
        return {**info, "base_revision": before, "revision": store.head(db),
                "previous": previous, "plan": plan, "lock": lock,
                "required": sorted(required), "denied": sorted(required - _PERMISSIONS),
                "added_permissions": sorted(required - set(old.get("permissions", []))),
                "missing": sorted(set(lock["capabilities"]) - _CAPABILITIES)}


def resolve(root: Path, spec: str, *, active=True) -> dict:
    with closing(store.connect(root)) as db:
        db.execute("BEGIN")
        name, version, current = _spec(db, spec)
        manifest, digest = _read(db, name, version, [f"{name}@{version}"])
        info = _info(name, version, digest, current["version"] if current else None)
        lock = _lock(db, name, version)
        if active:
            _check(lock)
            if not info["active"]:
                raise B3DError("NOT_FOUND", "此版本尚未啟用，請先執行 tool install。",
                               {"spec": info["spec"]})
        if info["active"] and _json(lock) != current["lock_json"]:
            raise B3DError("REVISION_CONFLICT", "依賴鎖與登錄內容不符，拒絕執行。",
                           {"spec": info["spec"]})
        return {**info, "manifest": manifest, "lock": lock, "revision": store.head(db)}


def pinned(root: Path, spec: str, digest: str, *, lock_digest=None) -> dict:
    """重播時只接受呼叫端指定的舊快照，不根據啟用狀態替換版本。"""
    info = resolve(root, spec, active=False)
    _check(info["lock"])
    if (info["digest"] != digest or
            (lock_digest is not None and info["lock"]["digest"] != lock_digest)):
        raise B3DError("REVISION_CONFLICT", "重播所需的工具或依賴摘要不符。",
                       {"spec": spec})
    return info


def search(root: Path, query: str = "") -> dict:
    items = []
    with closing(store.connect(root)) as db:
        db.execute("BEGIN")
        if _registered(db):
            for row in db.execute("""SELECT p.*, a.version AS active_version
                    FROM tool_packages p LEFT JOIN tool_active a ON p.id=a.id
                    ORDER BY p.id,p.version"""):
                info = _info(row["id"], row["version"], row["digest"], row["active_version"])
                description = json.loads(row["manifest"]).get("description", "")
                if query.casefold() in (info["spec"] + " " + description).casefold():
                    items.append({**info, "description": description})
        return {"items": items, "revision": store.head(db)}
