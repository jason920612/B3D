"""M8 的創作索引。來源版本與平台包分別發布，讀者固定摘要。"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

from . import B3DError

PORTABLE = "b3d.portable/1"


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checked(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise B3DError("INVALID_ARGUMENT", "摘要須為小寫 SHA-256。")
    return value


def write(path, data, *, immutable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(".stage-" + uuid.uuid4().hex)
    try:
        with temp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if immutable and os.name == "nt":
            # A concurrent Windows reader can block replacement of an
            # already published block. Rename without replacing its peer.
            try:
                os.rename(temp, path)
            except FileExistsError:
                if path.read_bytes() != data:
                    raise B3DError("INTEGRITY_ERROR", "並行發布的唯讀資產內容不符。") from None
        else:
            os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def load(path, expected):
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise B3DError("MISSING_DEPENDENCY", "資產版本或資料塊不存在。", {"chain": [path.name]}) from None
    if digest(data) != expected:
        raise B3DError("INTEGRITY_ERROR", "資產內容摘要不符。", {"path": str(path), "expected": expected})
    return data


def pin(folder, path, expected):
    """相依檔依摘要另存，編輯依據不再跟著外部路徑改變。"""
    target = folder/"dependencies"/checked(expected)
    if not target.is_file():
        write(target,load(path,expected))
    load(target,expected)
    return expected


def index(folder):
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "sources.sqlite3", timeout=20)
    db.execute("CREATE TABLE IF NOT EXISTS heads(id TEXT PRIMARY KEY, revision TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS refs(id TEXT, revision TEXT, world TEXT, manifest TEXT, "
               "PRIMARY KEY(id,revision,world,manifest))")
    return db


def _head(db, asset_id):
    row = db.execute("SELECT revision FROM heads WHERE id=?", (asset_id,)).fetchone()
    return row and row[0]


def head(folder, asset_id):
    with closing(index(folder)) as db:
        return _head(db, asset_id)


def read(folder, asset_id, revision=None):
    revision = revision or head(folder, asset_id)
    if not revision:
        raise B3DError("NOT_FOUND", "沒有此創作來源。", {"asset_id": asset_id})
    entry = json.loads(load(folder / "versions" / checked(revision), revision))
    if entry["asset_id"] != asset_id:
        raise B3DError("REVISION_CONFLICT", "指定版本屬於其他資產。")
    return dict(entry, revision=revision)


def source_mapping(asset_id, asset):
    mapping = {}
    for key, node in asset["nodes"].items():
        source = node.get("source") or {}
        generated = any(source.get(k) for k in ("b3d_source", "b3d_world_tool", "source_key", "generated"))
        write_mode = "override" if generated else "native_copy"
        fields = {}
        for field in ("matrix", "position", "parent", "visible", "materials", "base_color",
                      "camera", "light", "components", "mesh", "delete"):
            mode = {"base_color": "instance", "mesh": "replace"}.get(field, write_mode)
            sub = node.get("materials") if field in ("materials", "base_color") else node.get("mesh")
            fields[field] = dict(field=field, write=mode, sub_asset_id=sub)
        mapping[key] = dict(asset_id=asset_id, entity_id=key, source=source, fields=fields)
    return mapping


def publish(folder, asset_id, asset, path, params, base_revision, transaction_id=None):
    path = Path(path)
    data = path.read_bytes()
    source_digest = digest(data)
    if params.get("input_digest", source_digest) != source_digest:
        raise B3DError("REVISION_CONFLICT", "求值期間來源檔案已變更。")
    # 固定內容直接以摘要作檔名，避免 Windows 多層工作區的暫存檔超過 MAX_PATH。
    native = folder / "originals" / (source_digest + path.suffix.lower())
    if not native.exists():
        write(native, data)
    load(native, source_digest)
    entry = dict(asset_id=asset_id, asset=asset, path=str(native), source_digest=source_digest,
                 source_map=source_mapping(asset_id, asset), base_revision=base_revision,
                 params={k: v for k, v in params.items() if k not in ("previous", "input_digest")},
                 transaction_id=transaction_id)
    payload = encode(entry)
    revision = digest(payload)
    with closing(index(folder)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        current = _head(db, asset_id)
        if current != base_revision and current != revision:
            raise B3DError("REVISION_CONFLICT", "來源已更新，請檢視新基準。",
                           {"asset_id": asset_id, "current": current, "base": base_revision})
        write(folder / "versions" / revision, payload)
        db.execute("INSERT OR REPLACE INTO heads VALUES(?,?)", (asset_id, revision))
    return dict(entry, revision=revision)


def manifest(folder, manifest_digest):
    return json.loads(load(folder / "manifests" / checked(manifest_digest), manifest_digest))


def local_sources(folder, manifest_digest, data, asset_id, revision):
    """Only explicitly compiled local revisions may participate in writeback."""
    refs = [ref for ref in data["sources"] if ref["asset_id"] == asset_id]
    if not refs:
        return []
    if data.get("source_identity") == PORTABLE:
        with closing(index(folder)) as db:
            row = db.execute("SELECT 1 FROM refs WHERE id=? AND revision=? AND world=? AND manifest=?",
                             (asset_id, revision, data["world_id"], manifest_digest)).fetchone()
        if not row:
            return []
        from .m8_compile import portable_revision
        revision = portable_revision(read(folder, asset_id, revision))
    return [ref for ref in refs if ref["revision"] == revision]
