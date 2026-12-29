"""可攜目錄快照。只載入白名單資料列，資料庫結構一律取自本機程式。"""
from __future__ import annotations

from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile

from . import B3DError, store

_BASE = ("workspace", "revisions", "plans", "world_heads")
_ASSETS = ("asset_versions", "asset_heads", "asset_links")
_COLLAB = ("collab_events", "collab_conflicts")
_FORMAT = "b3d-workspace/1"
_M3_FORMAT = "b3d-workspace/2"
_M3 = ("studio_versions", "tool_packages", "tool_active", "tool_runs", "sim_runs")
_TABLES = _BASE + _ASSETS + _COLLAB + _M3
_TYPES = {"blend": "blend", "preview": "png"}


def _require(ok, reason):
    if not ok:
        raise B3DError("INVALID_ARGUMENT", reason)


def _has(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                      (table,)).fetchone() is not None


def check_world(db, world_id):
    """唯讀檢查。只有缺件匯入的副本會有此表。"""
    if _has(db, "bundle_missing"):
        missing = [json.loads(row[0]) for row in db.execute(
            "SELECT item FROM bundle_missing WHERE world_id=?", (world_id,))]
        if missing:
            raise B3DError("MISSING_DEPENDENCY", "匯入的世界缺少相依檔案，請從完整封裝重新匯入。",
                           {"world_id": world_id, "missing": missing})


def _dump(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True,
                      allow_nan=False).encode("utf-8")


def _sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _path(folder, relative):
    path = folder / relative
    _require(path.resolve() == path, "封裝項目不可透過連結轉向其他路徑。")
    return path


def _published_files(row):
    """只接受該版結果明列的產物，包含序列逐幀及 OBJ 所需的材質檔。"""
    files = {"scene.blend"}
    for result in json.loads(row["payload"])["results"]:
        refs = [result.get("path"), *result.get("files", [])]
        for ref in refs:
            if not isinstance(ref, str) or not ref.startswith("studio://"):
                continue
            rel = ref.removeprefix("studio://").replace("\\", "/")
            parts = rel.split("/")
            _require(all(re.fullmatch(r"[\w-][\w.-]*", s) and not s.endswith(".")
                         and not Path(s).is_reserved() for s in parts), "場景產物路徑不合法。")
            files.add(rel)
    return sorted(files)


def _copy_studio(source, destination, data):
    """只複製資料庫已發布的版本。來源及目的地均由已驗證的相對路徑組成。"""
    files = []
    seen = set()
    for row in data.get("studio_versions", []):
        directory = row["directory"]
        _require(re.fullmatch(r"[.]b3d/studio/[0-9a-f]{32}", directory)
                 and directory not in seen, "場景版本目錄不合法或重複。")
        seen.add(directory)
        relative = Path(directory).relative_to(".b3d")
        base = _path(source, relative)
        for name in _published_files(row):
            path = _path(base, name)
            if not path.is_file():
                raise B3DError("MISSING_DEPENDENCY", "缺少已發布的 Blender 場景或產物。",
                               {"scene_id": row["scene_id"], "revision": row["revision"],
                                "file": name})
            rel = path.relative_to(source)
            digest = _sha(path)
            if name == "scene.blend":
                _require(digest == row["sha256"], "場景版本摘要不符。")
            dest = destination / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with path.open("rb") as src, dest.open("xb") as out:
                shutil.copyfileobj(src, out)
            _require(_sha(dest) == digest, "搬移期間場景產物已變更。")
            files.append({"path": rel.as_posix(), "sha256": digest})
    return files


def _asset(row):
    digest = row["payload"]
    _require(re.fullmatch("[0-9a-f]{64}", digest), "資產摘要不合法。")
    return {"asset_id": row["asset_id"], "version": row["version"],
            "revision": row["version"], "path": f"assets/{digest}.json", "sha256": digest}


def _report(path, data, assets, missing, affected):
    ws = data["workspace"][0]
    return {"workspace_id": ws["workspace_id"], "revision": ws["head"], "path": str(path),
            "assets": assets, "missing": missing, "affected_worlds": sorted(affected),
            "worlds": [r["world_id"] for r in data["world_heads"]],
            "scenes": sorted({r["scene_id"] for r in data.get("studio_versions", [])}),
            "tool_packages": len(data.get("tool_packages", [])),
            "tool_runs": len(data.get("tool_runs", [])),
            "sim_runs": len(data.get("sim_runs", []))}


def _export(root, folder, expected):
    with closing(store.connect(root)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if expected is not None and expected != store.head(db):
            raise B3DError("REVISION_CONFLICT", "攜出的工作空間版本不符。")
        if _has(db, "bundle_missing") and db.execute("SELECT 1 FROM bundle_missing").fetchone():
            raise B3DError("MISSING_DEPENDENCY", "請使用沒有缺件的完整工作空間攜出。")
        data = {name: [dict(r) for r in db.execute(f"SELECT * FROM {name} ORDER BY rowid")]
                for name in _TABLES if _has(db, name)}

    (folder / "assets").mkdir()
    (folder / "artifacts").mkdir()
    assets = []
    for row in data.get("asset_versions", []):
        raw = row["payload"].encode("utf-8")
        row["payload"] = hashlib.sha256(raw).hexdigest()
        item = _asset(row)
        assets.append(item)
        (folder / item["path"]).write_bytes(raw)

    files = {}
    for rev in data["revisions"]:
        if not rev["world_revision"]:
            continue
        artifacts = json.loads(rev["artifacts"])
        for key, ext in _TYPES.items():
            if not artifacts.get(key):
                continue
            src = (root / artifacts[key]).resolve()
            _require(src.is_relative_to(root), "產物不在工作空間內。")
            if not src.is_file():
                raise B3DError("MISSING_DEPENDENCY", "原始工作空間缺少產物。", {"path": str(src)})
            digest = _sha(src)
            relative = f"artifacts/{digest}.{ext}"
            if relative not in files:
                shutil.copyfile(src, folder / relative)
                _require(_sha(folder / relative) == digest, "搬移期間產物已變更。")
                files[relative] = {"path": relative, "sha256": digest}
            artifacts[key] = relative
        rev["artifacts"] = store._encode(artifacts)
    raw = _dump(data)
    (folder / "workspace.json").write_bytes(raw)
    report = _report(folder, data, assets, [], {})
    manifest = dict(format=_FORMAT, workspace_id=report["workspace_id"],
                    revision=report["revision"], sha256=hashlib.sha256(raw).hexdigest(),
                    assets=assets, files=list(files.values()))
    if set(_M3).intersection(data):
        manifest.update(format=_M3_FORMAT, studio=_copy_studio(root / ".b3d", folder, data))
    (folder / "manifest.json").write_bytes(_dump(manifest))
    return report


def _restore(db, data, blocked, missing):
    # 由本機結構取欄位順序，避免將封裝內容用作 SQL 識別碼。
    db.execute("PRAGMA defer_foreign_keys=ON")
    db.execute("DELETE FROM workspace")
    db.execute("DELETE FROM revisions")
    if set(data).intersection(_ASSETS):
        from . import assets
        assets.ensure(db)
    if set(data).intersection(_COLLAB):
        from . import collab_store
        collab_store.ensure_schema(db)
    if "studio_versions" in data:
        from . import studio
        studio.ensure(db)
    if "sim_runs" in data:
        from . import sim
        sim.ensure(db)
        for row in data["sim_runs"]:
            _require(sim._id(row["data"]) == row["run_id"], "模擬輸入或檢查點摘要不符。")
    has_tools = "tool_packages" in data or "tool_active" in data
    if has_tools:
        from . import tool_registry
        tool_registry.ensure_schema(db)
    if "tool_runs" in data:
        from . import tools
        tools._runs(db)
    for name in _TABLES:
        if name not in data:
            continue
        cols = [r["name"] for r in db.execute(f"PRAGMA table_info({name})")]
        marks = ",".join("?" for _ in cols)
        for row in data[name]:
            _require(set(row) == set(cols), "不支援的工作空間欄位。")
            db.execute(f"INSERT INTO {name} VALUES ({marks})", [row[k] for k in cols])
    if has_tools:
        tool_registry.verify(db)
    if missing:
        db.execute("CREATE TABLE bundle_missing(world_id TEXT, item TEXT)")
        # 沒有現行引用的歷史缺件也須記下，避免再攜出時遺失版本。
        db.executemany("INSERT INTO bundle_missing VALUES (NULL,?)",
                       [(store._encode(item),) for item in missing])
        db.executemany("INSERT INTO bundle_missing VALUES (?,?)",
                       [(w, store._encode(m)) for w, items in blocked.items() for m in items])


def _import(bundle, folder, destination):
    manifest = json.loads(_path(bundle, "manifest.json").read_bytes())
    _require(manifest["format"] in (_FORMAT, _M3_FORMAT), "不支援的封裝版本。")
    raw = _path(bundle, "workspace.json").read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == manifest["sha256"], "工作空間摘要不符。")
    data = json.loads(raw)
    _require(set(_BASE) <= set(data) <= set(_TABLES), "不支援的資料表。")
    is_m3 = manifest["format"] == _M3_FORMAT
    _require(is_m3 == bool(set(_M3).intersection(data)), "封裝版本與資料表不符。")
    ws = data["workspace"][0]
    _require(len(data["workspace"]) == 1 and ws["workspace_id"] == manifest["workspace_id"]
             and ws["head"] == manifest["revision"], "工作空間識別或版本不符。")
    store.init(folder, ws["name"])
    assets, missing, blocked = [], [], {}
    refs = {}
    for row in data.get("asset_links", []):
        refs.setdefault((row["asset_id"], row["version"]), set()).add(row["world_id"])
    heads = {row["world_revision"]: row["world_id"] for row in data["world_heads"]}
    plans = {r["plan_id"]: json.loads(r["payload"]) for r in data["plans"]}
    for rev in data["revisions"]:
        if rev["world_revision"] in heads:
            world_id = heads[rev["world_revision"]]
            _require(rev["world_id"] == world_id, "世界索引與版本不符。")
            plan = plans[rev["plan_id"]]
            _require(plan["world_id"] == world_id, "計畫與世界不符。")
            for link in plan["model"].get("bindings", []):
                refs.setdefault((link["asset_id"], link["version"]), set()).add(world_id)
    if "asset_versions" in data:
        rows = data["asset_versions"]
        data["asset_versions"] = []
        for row in rows:
            item = _asset(row)
            assets.append(item)
            src = _path(bundle, item["path"])
            if not src.is_file():
                missing.append(item)
                for world_id in refs.get((row["asset_id"], row["version"]), ()):
                    blocked.setdefault(world_id, []).append(item)
                continue
            raw = src.read_bytes()
            _require(hashlib.sha256(raw).hexdigest() == item["sha256"], "資產摘要不符。")
            material = json.loads(raw)
            _require(isinstance(material, dict)
                     and re.fullmatch("#[0-9a-fA-F]{6}", material.get("color", "")), "資產格式不符。")
            row["payload"] = raw.decode("utf-8")
            data["asset_versions"].append(row)
    _require(assets == manifest["assets"], "資產清單不符。")
    _require(set(refs) <= {(a["asset_id"], a["version"]) for a in assets}, "資產引用不完整。")

    files = {}
    (folder / ".b3d" / "artifacts").mkdir(exist_ok=True)
    for rev in data["revisions"]:
        if not rev["world_revision"]:
            continue
        artifacts = json.loads(rev["artifacts"])
        for key, ext in _TYPES.items():
            relative = artifacts.get(key)
            if not relative:
                continue
            _require(re.fullmatch(r"artifacts/[0-9a-f]{64}[.]" + ext, relative), "產物路徑不合法。")
            src = _path(bundle, relative)
            digest = src.stem
            item = {"path": relative, "sha256": digest}
            files[relative] = item
            dst = folder / ".b3d" / relative
            if not src.is_file():
                if item not in missing:
                    missing.append(item)
                if rev["world_revision"] in heads:
                    blocked.setdefault(rev["world_id"], []).append(item)
            elif not dst.exists():
                shutil.copyfile(src, dst)
                _require(_sha(dst) == digest, "產物摘要不符。")
            artifacts[key] = str(destination / ".b3d" / relative)
        rev["artifacts"] = store._encode(artifacts)
    _require(list(files.values()) == manifest["files"], "產物清單不符。")
    if is_m3:
        _require(_copy_studio(bundle, folder / ".b3d", data) == manifest["studio"],
                 "場景產物清單或摘要不符。")
    with closing(store.connect(folder)) as db, store.transaction(db):
        _restore(db, data, blocked, missing)
    return _report(destination, data, assets, missing, blocked)


def dispatch(root: Path, request: dict) -> dict:
    op = request["operation"]
    _require(op in ("workspace.export", "workspace.import"), "未知的封裝操作。")
    path = request["parameters"].get("path")
    _require(isinstance(path, str) and path.strip(), "請指定封裝目錄。")
    try:
        path = Path(path).expanduser().resolve()
        root = Path(root).resolve()
        target = path if op == "workspace.export" else root
        if target.exists():
            raise B3DError("REVISION_CONFLICT", "目的目錄已存在，請指定新目錄。",
                           {"path": str(target)})
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as stage:
            folder = Path(stage) / "snapshot"
            folder.mkdir()
            if op == "workspace.export":
                report = _export(root, folder, request.get("base_revision"))
            else:
                report = _import(path, folder, target)
            folder.rename(target)
        return dict(report, path=str(target))
    except FileNotFoundError as exc:
        raise B3DError("NOT_FOUND", "找不到封裝索引或來源檔。") from exc
    except (KeyError, IndexError, AttributeError, ValueError, TypeError, RecursionError,
            OverflowError, sqlite3.Error, OSError) as exc:
        raise B3DError("INVALID_ARGUMENT", "封裝格式或目錄不正確。",
                       {"reason": str(exc)}) from exc
