"""Optional authenticated M20 member reuse. No changes to release identity or channels."""
from hashlib import sha256
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
from tempfile import TemporaryDirectory
from time import monotonic
import zlib
import zipfile

from . import B3DError, m20_archive as archive, m20_transfer as transfer


MAX_ARCHIVE = 64 * 1024**2
MAX_EXPANDED = 96 * 1024**2
MAX_MEMBERS = 8192


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def name(previous, target):
    require(all(re.fullmatch("[0-9a-f]{64}", s) for s in (previous, target)), "digest")
    pair = sha256((previous + target).encode("ascii")).hexdigest()
    return f"b3d-delta-{pair}.v1"


def identity(old_id, size, row):
    return dict(format="b3d.delta.1", product=row["product"], platform=row["platform"],
                source_sha256=old_id, source_size=size, target_sha256=row["artifact_id"],
                target_size=row["size"])


def build(previous, old_row, target, row):
    """Build a candidate sidecar. The caller decides separately whether to sign it."""
    require(all(old_row[k] == row[k] for k in ("platform", "product")), "pair")
    require(max(old_row["size"], row["size"]) <= MAX_ARCHIVE, "archive_limit")
    old = archive.verify(previous, old_row)
    new = archive.verify(target, row)
    same = {f["path"]: f["sha256"] for f in old["files"]}
    needed = {f["path"] for f in new["files"] if same.get(f["path"]) != f["sha256"]}
    manifest = archive._json(new)
    require(sha256(manifest).hexdigest() == row["manifest_digest"], "manifest")
    require(len(new["files"]) <= MAX_MEMBERS and
            sum(f["size"] for f in new["files"]) + len(manifest) <= MAX_EXPANDED, "expanded_limit")
    header = identity(old_row["artifact_id"], old_row["size"], row)
    header.update(manifest_size=len(manifest), literals=sorted(needed))
    payload = bytearray(archive._json(header))
    payload.extend(manifest)
    for key, _, stream, _ in archive._members(target, row["platform"]):
        if key in needed:
            payload.extend(stream.read())
    require(len(payload) <= MAX_EXPANDED, "patch_limit")
    return zlib.compress(payload, level=6)


def rebuild(previous, base, row, patch, output):
    """Only reconstruct in a private, temporary directory. Never extract a path from a patch."""
    decoder = zlib.decompressobj()
    raw = decoder.decompress(patch, MAX_EXPANDED + 1)
    require(len(raw) <= MAX_EXPANDED and decoder.eof and not decoder.unused_data, "patch_encoding")
    end = raw.index(b"\n", 0, 2**20)
    header = json.loads(raw[:end])
    size = header.pop("manifest_size")
    literals = header.pop("literals")
    require(header == identity(base, previous.stat().st_size, row), "patch_identity")
    offset = end + 1
    require(type(size) is int and 0 < size <= 8 * 1024**2, "patch_manifest_size")
    manifest = raw[offset:offset+size]
    offset += size
    require(sha256(manifest).hexdigest() == row["manifest_digest"], "patch_manifest")
    entries = json.loads(manifest)["files"]
    require(len(entries) <= MAX_MEMBERS and sum(f["size"] for f in entries) + size <= MAX_EXPANDED,
            "expanded_limit")
    by_path = {f["path"]: f for f in entries}
    require(len(entries) == len(by_path) and literals == sorted(set(literals))
            and set(literals) <= set(by_path), "patch_members")
    files = {"manifest.json": (manifest, 0o644, "release")}
    for key in literals:
        item = by_path[key]
        content = raw[offset:offset+item["size"]]
        offset += item["size"]
        require(sha256(content).hexdigest() == item["sha256"], "literal_digest")
        files[key] = (content, item["mode"], item["component"])
    require(offset == len(raw), "patch_trailing")
    reused = 0
    for key, _, stream, length in archive._members(previous, row["platform"]):
        if key in by_path and key not in files:
            item = by_path[key]
            require(length == item["size"], "source_member_size")
            content = stream.read(length + 1)
            require(sha256(content).hexdigest() == item["sha256"], "source_member_digest")
            files[key] = (content, item["mode"], item["component"])
            reused += length
    require(len(files) == len(entries) + 1, "source_member_missing")
    archive._write(output, files, archive._inventory(files), row["platform"])
    require(transfer._valid(output, row["size"], row["artifact_id"]), "rebuilt_digest")
    archive.verify(output, row)
    return reused


def fetch(row, url, cache, destination, *, base, context, max_bytes=None):
    """Use an optional top-level target from the same refresh as the authorized new package."""
    from tuf.api import exceptions
    start = monotonic()
    detail = dict(source_sha256=base, downloaded_bytes=0)
    fallback = False
    transfer._layout(row)
    cache, destination = transfer._local(cache), transfer._local(destination)
    try:
        require(not os.path.lexists(destination), "existing_destination")
        require(row["size"] <= MAX_ARCHIVE, "archive_limit")
        key = name(base, row["artifact_id"])
        previous = transfer._local(destination.parent / base)
        require(previous.exists() and previous.stat().st_size <= MAX_ARCHIVE and
                transfer._valid(previous, previous.stat().st_size, base), "source_unavailable")
        require(key in context["targets"], "unsigned_or_missing")
        info = context["client"].get_targetinfo(key)
        require(info and info.path == key and re.fullmatch("[a-f0-9]{64}", info.hashes.get("sha256","")),
                "unsigned_or_missing")
        require(0 < info.length < row["size"], "no_savings")
        needed = info.length + row["size"]
        require((max_bytes is None or needed <= max_bytes)
                and shutil.disk_usage(destination.parent).free >= needed, "budget")
        with TemporaryDirectory(dir=destination.parent, prefix=".delta-") as tmp:
            patch, output = Path(tmp)/"patch", Path(tmp)/"result"
            context["client"].download_target(info, filepath=str(patch))
            data = patch.read_bytes()
            info.verify_length_and_hashes(data)
            detail["reused_member_bytes"] = rebuild(previous, base, row, data, output)
            # No replacement, even if another process wins publication.
            if os.name == "nt":
                os.rename(output, destination)
            else:
                os.link(output, destination)
        detail["details"] = "verified"
    except (B3DError, OSError, HTTPException, exceptions.RepositoryError, exceptions.DownloadError,
            ValueError, KeyError, TypeError, AttributeError, zlib.error, EOFError,
            RecursionError, OverflowError, tarfile.TarError, zipfile.BadZipFile) as exc:
        fallback = True
        detail["details"] = str(exc)[:80] if type(exc) is ValueError else type(exc).__name__
    detail["downloaded_bytes"] = context.get("received", 0)
    delta_log = context.get("request_log", [])
    detail["requests"] = len(delta_log)
    if fallback:
        try:
            result = transfer.fetch(row, url, cache, destination, max_bytes=max_bytes)
        except B3DError as exc:
            exc.details["delta"] = detail
            exc.details["downloaded_bytes"] = exc.details.get("downloaded_bytes", 0) + detail["downloaded_bytes"]
            exc.details["request_log"] = delta_log + exc.details.get("request_log", [])
            exc.details["requests"] = len(exc.details["request_log"])
            raise
        detail["full_path_bytes"] = result["downloaded_bytes"]
        result["downloaded_bytes"] += detail["downloaded_bytes"]
        result["request_log"] = delta_log + result["request_log"]
        result["requests"] = len(result["request_log"])
    else:
        result = dict(mode="delta", size=row["size"], artifact_id=row["artifact_id"],
                      downloaded_bytes=detail["downloaded_bytes"], required_bytes=needed,
                      destination=str(destination), requests=len(delta_log), request_log=delta_log,
                      cached_bytes_written=0, downloaded_chunks=0, reused_chunks=0, reused_bytes=0,
                      invalid_chunks=0, chunk_count=len(row["chunks"]))
    result.update(delta=detail, elapsed_ms=round((monotonic()-start)*1000, 3))
    return result
