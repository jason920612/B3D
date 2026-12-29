"""工作空間私有建置目錄。通道只持有建置 ID，舊版紀錄不可覆蓋。"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from . import B3DError, engine, store


def _open(root):
    db = store.connect(root)
    try:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS forge_builds(
          id TEXT PRIMARY KEY, info TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS forge_tests(
          id TEXT UNIQUE, build TEXT NOT NULL, report TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS forge_history(
          id INTEGER PRIMARY KEY, channel TEXT, previous TEXT, build TEXT, action TEXT,
          actor TEXT, test_id TEXT, revision TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE INDEX IF NOT EXISTS forge_history_latest ON forge_history(channel,id);
        """)
    except Exception:
        db.close()
        raise
    return closing(db)


def _channel(ref):
    if not isinstance(ref, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}", ref) or ref == "official":
        raise B3DError("INVALID_ARGUMENT", "無效通道名稱。")
    return ref


def _latest(db, channel):
    return db.execute("SELECT * FROM forge_history WHERE channel=? ORDER BY id DESC LIMIT 1",
                      (_channel(channel),)).fetchone()


def _info(db, key):
    row = db.execute("SELECT info FROM forge_builds WHERE id=?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def _official():
    return dict(engine.probe_path(), profile="official")


def resolve(root: Path, ref="stable"):
    if ref == "official":
        return _official()
    with _open(root) as db:
        key = ref
        if not isinstance(ref, str) or not ref:
            raise B3DError("INVALID_ARGUMENT", "缺少建置識別。")
        if not ref.startswith("sha256:"):
            latest = _latest(db, ref)
            if latest:
                key = latest["build"]
            elif ref == "stable":
                return _official()
            else:
                raise B3DError("NOT_FOUND", "找不到指定通道。", {"channel": ref})
        info = _info(db, key)
    if info:
        # 套件搬移時可從當前官方安裝重新定位完全相同的原版。
        if info.get("profile") == "official" and not Path(info["path"]).is_file():
            current = _official()
            if current.get("build_id") == key:
                return current
        engine.verify(info)
        return info
    official = _official()
    if key == official.get("build_id"):
        return official
    raise B3DError("REVISION_CONFLICT", "找不到已鎖定的引擎建置。", {"build_id": key})


def _save(db, info):
    db.execute("INSERT OR IGNORE INTO forge_builds(id,info) VALUES(?,?)",
               (info["build_id"], store._encode(info)))
    return _info(db, info["build_id"])


def register(root, info, *, expected_id=None):
    profile = info.get("profile")
    if profile not in ("extension", "release") or not info.get("source_digest") or not info.get("path"):
        raise B3DError("INVALID_ARGUMENT", "建置必須提供 profile、source_digest 與 path。")
    exe = Path(info["path"]).resolve()
    boot = info.get("bootstrap")
    files = info.get("files", [])
    if profile == "extension" and (not boot or not files):
        raise B3DError("INVALID_ARGUMENT", "擴充版必須包含啟動腳本與本機二進位檔。")
    files = [str(Path(f).resolve()) for f in files]
    boot = str(Path(boot).resolve()) if boot else None
    data = engine.probe_path(exe)
    if not data["available"]:
        raise B3DError("CAPABILITY_UNAVAILABLE", "驗證候選啟動失敗。", data)
    paths = files + ([boot] if boot else [])
    hashes = {p: "sha256:" + engine._digest(Path(p)) for p in paths}
    required = "city-node" if profile == "extension" else info.get("required_suite", "smoke")
    entries = []
    for path, digest in hashes.items():
        filename = Path(path)
        if not filename.is_relative_to(exe.parent):
            raise B3DError("INVALID_ARGUMENT", "建置相依檔案必須在引擎目錄內。")
        # 既有 extension 只有固定的根層 DLL 和啟動腳本，其識別維持相容。
        label = filename.relative_to(exe.parent).as_posix() if profile == "release" else filename.name
        entries.append((label, digest))
    identity = [profile, data["build_id"], info["source_digest"], sorted(entries)]
    if profile == "release" and required != "smoke":
        identity.append(required)
    digest = "sha256:" + hashlib.sha256(store._encode(identity).encode()).hexdigest()
    if expected_id is not None and digest != expected_id:
        raise B3DError("REVISION_CONFLICT", "建置目錄的引擎或相依內容與原始清單不符。",
                       {"expected": expected_id, "actual": digest})
    resolved = {**info, **data, "binary_id": data["build_id"], "engine_id": profile, "required_suite": required,
                "build_id": digest, "bootstrap": boot, "files": files, "file_hashes": hashes}
    with _open(root) as db:
        if expected_id is not None:
            _relocate(db, resolved)
        saved = _save(db, resolved)
    engine.verify(saved)
    return saved


def _relocate(db, info):
    """只允許重新定位同一鎖定版本，保留所有指向該版本的引用。"""
    old = _info(db, info["build_id"])
    if old and old["path"] != info["path"]:
        if old["profile"] == "official" and info["profile"] == "external":
            # 同一份原版從 full 搬移至 core 時，保留既有的原版身分及回退資格。
            info = dict(info, profile="official", engine_id="official")
        elif old["profile"] != info["profile"]:
            raise B3DError("REVISION_CONFLICT", "不可將已鎖定的候選改成其他建置類別。")
        db.execute("UPDATE forge_builds SET info=? WHERE id=?",
                   (store._encode(info), info["build_id"]))


def record_test(root, build_id, report):
    if (report.get("build_id") != build_id or type(report.get("passed")) is not bool
            or not isinstance(report.get("suite"), str) or not report["suite"]):
        raise B3DError("INVALID_ARGUMENT", "驗證報告缺少建置、測試套件或結果。")
    info = resolve(root, build_id)
    test_id = "test_" + uuid4().hex
    with _open(root) as db, store.transaction(db):
        _save(db, info)
        db.execute("INSERT INTO forge_tests(id,build,report) VALUES (?,?,?)",
                   (test_id, build_id, store._encode(report)))
    return {"test_id": test_id, "build_id": build_id,
            "passed": report["passed"], "suite": report["suite"]}


def _validation(db, info):
    if info.get("profile") == "official":
        return {"passed": bool(info["available"]), "suite": "baseline", "test_id": None}
    row = db.execute("SELECT * FROM forge_tests WHERE build=? ORDER BY rowid DESC LIMIT 1",
                     (info["build_id"],)).fetchone()
    if not row:
        return {"passed": False, "suite": None, "test_id": None}
    report = json.loads(row["report"])
    required = info.get("required_suite", "city-node" if info["profile"] == "extension" else "smoke")
    relevant = report["suite"] == required or (required == "smoke" and report["suite"] == "city-node")
    return {"passed": relevant and report["passed"], "suite": report["suite"],
            "test_id": row["id"], "created": row["created"]}


def _change(root, op, params):
    channel = _channel(params.get("channel", "stable"))
    rollback = op == "engine.rollback"
    target = params.get("to") if rollback else params.get("build_id")
    actor = params.get("actor", "local")
    with _open(root) as db:
        previous = _latest(db, channel)
    if rollback and previous is None:
        raise B3DError("NOT_FOUND", "此通道沒有可回退的歷史。")
    if rollback and target is None:
        target = previous["previous"]
    if not isinstance(target, str) or (target != "official" and not target.startswith("sha256:")):
        raise B3DError("INVALID_ARGUMENT", "切換時須指定不可變建置 ID 或 official。")
    # 不在工作空間交易中啟動候選或雜湊大型程式。
    original = _official() if previous is None or params.get("expected") == "official" else None
    current_id = previous["build"] if previous else original.get("build_id")
    if not current_id and (rollback or previous or target == "official"):
        raise B3DError("CAPABILITY_UNAVAILABLE", "找不到可供回退的原版。")
    expected = params.get("expected", current_id)
    if expected == "official":
        expected = original.get("build_id")
    info = resolve(root, target)
    target_id = info.get("build_id")
    if not target_id:
        raise B3DError("CAPABILITY_UNAVAILABLE", "目標建置不可用。")
    with _open(root) as db, store.transaction(db):
        now = _latest(db, channel)
        if expected != current_id or (now and now["id"]) != (previous and previous["id"]):
            raise B3DError("REVISION_CONFLICT", "通道已變更，請檢查歷史。",
                           {"expected": expected, "actual": now["build"] if now else current_id})
        if rollback and not db.execute(
                "SELECT 1 FROM forge_history WHERE channel=? AND previous=?",
                (channel, target_id)).fetchone():
            raise B3DError("REVISION_CONFLICT", "此通道未曾使用指定的回退版本。")
        gate = _validation(db, info)
        if not gate["passed"]:
            raise B3DError("CAPABILITY_UNAVAILABLE", "候選尚未通過必要測試。", gate)
        if not previous and current_id:
            _save(db, original)
        _save(db, info)
        result = {"channel": channel, "build_id": target_id, "previous": current_id,
                  "actor": actor, "operation": op, "test_id": gate["test_id"]}
        if current_id == target_id:
            return dict(result, changed=False, revision=store.head(db))
        revision = store.advance(db, actor=actor, operation=op, details=result)
        db.execute("""INSERT INTO forge_history(channel,previous,build,action,actor,test_id,revision)
                      VALUES (?,?,?,?,?,?,?)""",
                   (channel, current_id, target_id, op, actor, gate["test_id"], revision))
    return dict(result, revision=revision, changed=True)


def dispatch(root: Path, request: dict) -> dict:
    op, params = request["operation"], request["parameters"]
    workspace = (root / ".b3d" / "workspace.sqlite3").is_file()
    if op == "engine.list":
        channel = os.environ.get("B3D_CHANNEL", "stable")
        if channel != "official":
            _channel(channel)
        info = resolve(root, channel) if workspace else _official()
        items = {info.get("build_id"): info}
        if workspace:
            with _open(root) as db:
                for row in db.execute("SELECT * FROM forge_builds ORDER BY rowid"):
                    build = json.loads(row["info"])
                    items[row["id"]] = dict(build, validation=_validation(db, build))
        return dict(info, channel=channel, items=list(items.values()), next_cursor=None)
    if op == "engine.inspect":
        info = resolve(root, params["build_id"])
        if workspace:
            with _open(root) as db:
                return dict(info, validation=_validation(db, info))
        return info
    if op == "engine.history":
        channel = _channel(params.get("channel", "stable"))
        with _open(root) as db:
            rows = db.execute("""SELECT id, channel, previous, build AS build_id, action AS operation,
                                 actor, test_id, revision, created FROM forge_history
                                 WHERE channel=? ORDER BY id DESC""", (channel,))
            return {"channel": channel, "items": [dict(row) for row in rows]}
    if op in {"engine.promote", "engine.rollback"}:
        return _change(root, op, params)
    raise B3DError("INVALID_ARGUMENT", "未知引擎操作。")
