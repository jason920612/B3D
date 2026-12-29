"""試玩證據和候選的分支私有儲存。"""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from . import B3DError


def directory(root, request):
    from .game import data_root
    d = data_root(root, request.get("branch", "main")) / "trial"
    if d.resolve() != d:
        raise B3DError("PERMISSION_DENIED", "試玩資料夾不可改指其他目錄。")
    d.mkdir(parents=True, exist_ok=True)
    return d


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _file(d, key):
    if not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,159}", key):
        raise B3DError("INVALID_ARGUMENT", "無效的研究識別碼。")
    path = d / (key + ".json")
    if path.resolve() != path:
        raise B3DError("PERMISSION_DENIED", "禁止透過連結讀寫試玩資料。")
    return path


def load(d, key, default=...):
    try:
        return json.loads(_file(d, key).read_bytes())
    except FileNotFoundError:
        if default is not ...:
            return default
        raise B3DError("NOT_FOUND", "找不到試玩或研究紀錄。", {"id": key})
    except ValueError as e:
        raise B3DError("PLAN_EXPIRED", "研究紀錄不完整。", {"id": key}) from e


def save(d, key, data):
    path = _file(d, key)
    tmp = d / (uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as f:
            f.write(encoded(data))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@contextmanager
def locked(d):
    lock = d / "transaction.sqlite3"
    if lock.resolve() != lock:
        raise B3DError("PERMISSION_DENIED", "交易檔不可使用連結。")
    with closing(sqlite3.connect(lock, timeout=30)) as db:
        db.execute("BEGIN IMMEDIATE")
        yield
        db.commit()
