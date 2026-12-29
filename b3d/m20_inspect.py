"""唯讀查詢同分支、同一世界集合的發行候選。"""
from contextlib import closing
import json
import re
import sqlite3

from . import B3DError
from .m20 import MATRIX, archive, checked, digest, read_lock


def _local(path):
    if path.resolve() != path:
        raise B3DError("PERMISSION_DENIED", "發行資料不可改指其他位置。")
    if path.exists():
        archive._reject_link(path)
    return path


def _history(path, index, section, page):
    history = _local(path/"history.db")
    if not history.exists():
        if section:
            return page(0, None, lambda start, limit: [])
        return dict(index=index, reports=[], channels=[])
    for suffix in ("-wal", "-shm", "-journal"):
        _local(path/("history.db" + suffix))
    with closing(sqlite3.connect(history.as_uri()+"?mode=ro", uri=True, timeout=90)) as db:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        queries = {
            "reports": ("report", "reports WHERE id=?", index["release_id"], "rowid"),
            "channels": ("event", "events WHERE scope=?", digest(index["targets"]), "channel,generation"),
        }

        def fetch(key, start=0, limit=-1):
            field, source, value, order = queries[key]
            sql = f"SELECT {field} FROM {source} ORDER BY {order} LIMIT ? OFFSET ?"
            return [json.loads(row) for row, in db.execute(sql, (value, limit, start))]

        if section is None:
            return dict(index=index, reports=fetch("reports"), channels=fetch("channels"))
        _, source, value, _ = queries[section]
        count, newest = db.execute(f"SELECT count(*),max(rowid) FROM {source}", (value,)).fetchone()
        return page(count, newest, lambda start, limit: fetch(section, start, limit))


def _sources(path, index):
    pid = checked(index["plan_id"])
    plan = read_lock(_local(path/(pid+".json")), "plan_id", pid, index["targets"])
    if any(plan[k] != index[k] for k in ("entry_world_id", "worlds", "base_revision", "validation")):
        raise B3DError("EXECUTION_FAILED", "計畫與發行索引不符。")
    yield dict(kind="plan", plan_id=pid, workspace=plan["workspace"], branch=plan["branch"],
               base_revision=plan["base_revision"], entry_world_id=plan["entry_world_id"],
               packaging=plan["packaging"], validation_id=plan["parameters"].get("validation_id"),
               validation=plan["validation"])
    for world_id, source in sorted(plan["worlds"].items()):
        yield dict(kind="world", world_id=world_id, **source)
    for package in index["packages"]:
        yield dict(kind="package", **{k: package[k] for k in (
            "product", "platform", "filename", "build_id", "manifest_digest", "artifact_id")})
    for lock in sorted(plan["locks"], key=lambda x: (x["platform"], x["product"])):
        for name, sha in sorted(lock["files"].items()):
            yield dict(kind="tool" if name.startswith("@") else "input", product=lock["product"],
                       platform=lock["platform"], path=name, sha256=sha)


def _inventory(path, index):
    folder = _local(path/checked(index["release_id"]))
    result = {}
    for item in index["packages"]:
        pair = item["product"], item["platform"]
        name = item["filename"]
        archive._validate_name(name)
        if pair not in MATRIX or pair in result or "/" in name:
            raise B3DError("EXECUTION_FAILED", "封裝檔名或產品不合法。")
        manifest = archive.verify(_local(folder/name), item)
        if manifest["plan_id"] != index["plan_id"] or manifest["worlds"] != index["worlds"]:
            raise B3DError("EXECUTION_FAILED", "封裝與發行計畫或世界鎖不同。")
        info = {k: item[k] for k in ("filename", "artifact_id", "manifest_digest", "build_id", "size")}
        result[pair] = (info, {row["path"]: row for row in manifest["files"]})
    return result


def _diff(path, previous, current):
    old = read_lock(_local(path/checked(previous)/"index.json"), "release_id", previous, current["targets"])
    for key in sorted((old.keys() | current.keys()) - {"packages", "release_id"}):
        if old.get(key) != current.get(key):
            yield dict(kind="index", field=key, before=old.get(key), after=current.get(key))
    left = _inventory(path, old)
    right = left if previous == current["release_id"] else _inventory(path, current)
    for product, platform in sorted(left.keys() | right.keys()):
        a, files = left.get((product, platform), (None, {}))
        b, changed = right.get((product, platform), (None, {}))
        if a != b:
            yield dict(kind="package", product=product, platform=platform, before=a, after=b)
        for name in sorted(files.keys() | changed.keys()):
            before, after = files.get(name), changed.get(name)
            if before != after:
                yield dict(kind="file", product=product, platform=platform, path=name,
                           change="added" if before is None else "removed" if after is None else "modified",
                           before=before, after=after)


def inspect_release(path, request, index):
    p = request["parameters"]
    previous = p.get("compare_release_id")
    section = p.get("section", "diff" if previous is not None else None)
    if (section == "diff") != (previous is not None):
        raise B3DError("INVALID_ARGUMENT", "diff 需要 compare_release_id，其他區段不接受比較版本。")
    if not section and ("cursor" in p or "limit" in p):
        raise B3DError("INVALID_ARGUMENT", "分頁請指定 section 或 compare_release_id。")
    limit = p.get("limit", 50)
    if type(limit) is not int or not 1 <= limit <= 200:
        raise B3DError("INVALID_ARGUMENT", "每頁筆數須介於 1 到 200。")

    def page(total, revision, fetch):
        key = digest([str(path), index["release_id"], previous, section, total, revision])
        start = 0
        if "cursor" in p:
            token = re.fullmatch(r"([1-9][0-9]{0,17}):([a-f0-9]{64})", p["cursor"])
            if not token:
                raise B3DError("INVALID_ARGUMENT", "無效的發行游標。")
            start = int(token[1])
            if token[2] != digest([key, start]) or start >= total:
                raise B3DError("PLAN_EXPIRED", "查詢條件或歷史已變動，請從第一頁開始。")
        end = start + limit
        out = dict(release_id=index["release_id"], section=section, total=total, items=fetch(start, limit),
                   next_cursor=f"{end}:{digest([key, end])}" if end < total else None)
        if previous is not None:
            out["compare_release_id"] = previous
        return out

    if section in (None, "reports", "channels"):
        return _history(path, index, section, page)
    if section == "sources":
        rows = list(_sources(path, index))
    elif section == "diff":
        rows = list(_diff(path, previous, index))
    elif section == "packages":
        rows = index["packages"]
    elif section == "compatibility":
        rows = [dict(field=k, value=v) for k,v in sorted(index["compatibility"].items())]
    else:
        raise B3DError("INVALID_ARGUMENT", "未知的發行查詢區段。")
    return page(len(rows), index["plan_id"], lambda start, n: rows[start:start+n])
