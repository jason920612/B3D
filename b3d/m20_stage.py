"""將已取得的本機封裝驗證並展開成原生安裝工具的輸入。此處不執行產品。"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory

from . import B3DError, m20_archive as archive


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("JSON 欄位重複。")
    return result


def _regular(path):
    archive._reject_link(path)
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"需要一般檔案 {path}")
    return info


def _index(raw, trusted, row):
    if archive._digest(raw) != trusted:
        raise ValueError("索引 SHA-256 與信任值不符。")
    try:
        index = json.loads(raw, object_pairs_hook=_object)
        identity = index.pop("release_id")
        if archive._digest(archive._json(index).rstrip(b"\n")) != identity:
            raise ValueError("發行索引 release_id 不符。")
        pair = row["product"], row["platform"]
        matches = [p for p in index["packages"] if (p["product"], p["platform"]) == pair]
        if len(matches) != 1 or archive._json(matches[0]) != archive._json(row):
            raise ValueError("指定的封裝紀錄與索引不符或重複。")
        # Only use the row decoded from the pinned bytes from here on.
        package = matches[0]
        if "filename" in package:
            archive._validate_name(package["filename"])
            if "/" in package["filename"]:
                raise ValueError("索引封裝檔名無效。")
        return identity, index, package
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("缺少索引或封裝欄位。") from exc


def _expected(package, manifest):
    pending = {f["path"]: f for f in manifest["files"]}
    exe = "b3d-" + package["product"] + (".exe" if package["platform"] == "windows-x64" else "")
    if exe not in pending or pending[exe]["mode"] != 0o755:
        raise ValueError(f"缺少產品執行檔或執行權限 {exe}")
    pending["manifest.json"] = {"sha256": package["manifest_digest"], "mode": 0o644}
    archive._names(pending)
    return pending


def _require_space(folder, required):
    free = shutil.disk_usage(folder).free
    if free < required:
        raise B3DError("RESOURCE_EXHAUSTED", "暫存空間不足。",
                       {"required_bytes": required, "available_bytes": free})


def _expanded_bytes(manifest):
    # Estimate occupied blocks for each member, manifest, and directory.
    def occupied(n):
        return ((n + 4095) // 4096) * 4096
    directories = {p for f in manifest["files"] for p in Path(f["path"]).parents}
    return (sum(occupied(f["size"]) for f in manifest["files"])
            + occupied(len(archive._json(manifest))) + 4096 * len(directories))


def _extract(snapshot, ready, package, expected):
    pending = expected.copy()
    ready.mkdir(mode=0o700)
    for name, mode, stream, size in archive._members(snapshot, package["platform"]):
        record = pending.pop(name, None)
        if record is None or record["mode"] != mode or record.get("size", size) != size:
            raise ValueError(f"成員不符 {name}")
        path = ready / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.parent.resolve().is_relative_to(ready):
            raise ValueError(f"成員路徑超出解壓目錄 {name}")
        with path.open("xb") as out:
            shutil.copyfileobj(stream, out, archive.CHUNK)
            if os.name != "nt":
                os.fchmod(out.fileno(), mode)
    if pending:
        raise ValueError(f"缺少成員 {sorted(pending)}")


def _verify_tree(ready, inventory):
    # Recheck materialized bytes, links and actual POSIX modes, not just archive headers.
    expected = inventory.copy()
    directories = {parent for name in expected for parent in Path(name).parents}
    archive._reject_link(ready)
    if not ready.is_dir():
        raise ValueError("解壓目的地必須是目錄。")
    pending = [ready]
    while pending:
        for path in pending.pop().iterdir():
            archive._reject_link(path)
            relative = path.relative_to(ready)
            if path.is_dir() and relative in directories:
                pending.append(path)
                continue
            name = relative.as_posix()
            record = expected.pop(name, None)
            info = _regular(path)
            if record is None or info.st_nlink != 1 or record.get("size", info.st_size) != info.st_size:
                raise ValueError(f"解壓後檔案不符 {name}")
            if os.name != "nt" and stat.S_IMODE(info.st_mode) != record["mode"]:
                raise ValueError(f"檔案系統未保留權限 {name}")
            with path.open("rb") as stream:
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    raise ValueError(f"檔案已被替換 {name}")
                if hashlib.file_digest(stream, "sha256").hexdigest() != record["sha256"]:
                    raise ValueError(f"解壓後 SHA-256 不符 {name}")
    if expected:
        raise ValueError(f"解壓後缺檔 {sorted(expected)}")
    json.loads((ready / "manifest.json").read_bytes(), object_pairs_hook=_object)


def _publish(ready, destination):
    if os.name == "nt":
        ready.rename(destination)  # Windows never replaces an existing destination.
        return
    # On Linux ordinary rename can replace a concurrently created empty directory.
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(ready), -100, os.fsencode(destination), 1):  # RENAME_NOREPLACE
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(destination))


def stage(index_path: Path, trusted_index_sha256: str, row: dict, archive_path: Path,
          destination: Path) -> dict:
    """回傳 game.install.update 首裝參數。升級時由呼叫者另填 expected_release_id。"""
    for path in (index_path, archive_path, destination):
        if path.absolute() != path.resolve():
            raise ValueError(f"不可經由連結或非標準路徑 {path}")
    index_path, archive_path, destination = (p.absolute() for p in (index_path, archive_path, destination))
    reuse = os.path.lexists(destination)
    index_info = _regular(index_path)
    raw = index_path.read_bytes()
    release, index, package = _index(raw, trusted_index_sha256, row)
    original = _regular(archive_path)
    if original.st_size != package.get("size"):
        raise ValueError("封裝大小與索引不符。")
    if not reuse:
        destination.parent.mkdir(parents=True, exist_ok=True)
        _require_space(destination.parent, original.st_size)
    with TemporaryDirectory(dir=None if reuse else destination.parent, prefix=".b3d-stage-") as temp:
        snapshot = Path(temp) / "archive"
        ready = Path(temp) / "product"
        # A downloaded path can be replaced. Verify and read our own private copy.
        with archive_path.open("rb") as src, snapshot.open("xb") as out:
            if not os.path.samestat(original, os.fstat(src.fileno())):
                raise ValueError("讀取前封裝已被替換。")
            shutil.copyfileobj(src, out, archive.CHUNK)
        manifest = archive.verify(snapshot, package)
        for key in ("plan_id", "worlds", "entry_world_id"):
            if key in index and index[key] != manifest.get(key):
                raise ValueError(f"清單與發行索引不符 {key}")
        expected = _expected(package, manifest)
        if not reuse:
            # The snapshot is already allocated on the destination filesystem.
            _require_space(ready.parent, _expanded_bytes(manifest))
            _extract(snapshot, ready, package, expected)
        _verify_tree(destination if reuse else ready, expected)
        if (not os.path.samestat(original, _regular(archive_path))
                or not os.path.samestat(index_info, _regular(index_path))
                or index_path.read_bytes() != raw):
            raise ValueError("解壓期間來源已被替換。")
        if not reuse:
            _publish(ready, destination)
    return {"product": package["product"], "platform": package["platform"], "release_id": release,
            "index_path": str(index_path), "source": str(destination),
            "trusted_index_sha256": trusted_index_sha256, "expected_release_id": None}
