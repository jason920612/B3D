"""跨版比較原包傳輸、舊塊補下載與同版離線重組，只寫入獨立量測目錄與指定報告。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import re
from tempfile import TemporaryDirectory

from m20_transfer_check import serve
from b3d.m20_archive import verify, _json
from b3d.m20_transfer import fetch


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / ".runtime/m20"
COST = BASE / "cost"
HOST = "windows-x64" if os.name == "nt" else "linux-x64"
PLATFORMS = ("windows-x64", "linux-x64")
PRODUCTS = ("player", "editor", "server", "sdk")
HARBORLIGHT = "36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d"


def require(ok, label):
    if not ok:
        raise ValueError(label)


def source(name, pin):
    folder = BASE / name / "packages"
    raw = (folder / "index.json").read_bytes()
    require(sha256(raw).hexdigest() == pin, name + " index")
    index = json.loads(raw)
    identity = index.copy()
    release = identity.pop("release_id")
    require(sha256(_json(identity).rstrip(b"\n")).hexdigest() == release, name + " release ID")
    rows = {(r["platform"], r["product"]): r for r in index["packages"]}
    require(len(index["packages"]) == 8 and
            set(rows) == {(host, role) for host in PLATFORMS for role in PRODUCTS}, "matrix")
    for (host, role), row in rows.items():
        ext = "zip" if host == "windows-x64" else "tar.gz"
        require(row["filename"] == f"b3d-{role}-{host}.{ext}", "filename")
    return folder, index["release_id"], rows


def cache_inventory(folder):
    if not folder.exists():
        return {}
    files = {}
    for path in folder.iterdir():
        require(path.is_file() and sha256(path.read_bytes()).hexdigest() == path.name, "chunk cache")
        files[path.name] = path.stat().st_size
    return files


def transfer(mode, row, cache, output, data, url, server=None):
    before = cache_inventory(cache)
    needed = {}
    for chunk in row["chunks"]:
        if chunk["sha256"] not in before:
            needed.setdefault(chunk["sha256"], chunk)
    missing = sum(c["size"] for c in needed.values())
    expected = missing + len(data)
    start = len(server.requests) if server else 0
    stats = fetch(row, url, cache, output, max_bytes=expected)
    requests = server.requests[start:] if server else []
    expected_ranges = [f"bytes={c['offset']}-{c['offset']+c['size']-1}" for c in needed.values()]
    if mode == "full":
        expected_ranges = expected_ranges[:1]
    expected_mode = "cache" if not needed else mode
    require(stats["mode"] == expected_mode and len(requests) == stats["requests"] == len(expected_ranges)
            and [r["range"] for r in requests] == expected_ranges
            and stats["request_log"] == [dict(range=r, status=200 if mode == "full" else 206)
                                        for r in expected_ranges], "HTTP ranges")
    after = cache_inventory(cache)
    require(after == {**before, **{k: v["size"] for k, v in needed.items()}}, "chunk preservation")
    require(stats["required_bytes"] == expected and stats["cached_bytes_written"] == missing
            and stats["downloaded_bytes"] == (len(data) if mode == "full" else missing)
            and stats["reused_bytes"] == len(data) - missing, "transfer accounting")
    require(data == output.read_bytes(), "archive byte comparison")
    manifest = verify(output, row)
    stored = sum(after.values()) + output.stat().st_size
    require(stored - sum(before.values()) == expected and not list(output.parent.rglob(".m20-*")),
            "stored bytes")
    return dict(elapsed_ms=stats["elapsed_ms"], mode=stats["mode"], requests=stats["request_log"],
                downloaded_bytes=stats["downloaded_bytes"], preexisting_cache_bytes=sum(before.values()),
                added_bytes=expected, final_bytes=stored, archive_sha256=row["artifact_id"],
                verified_members=len(manifest["files"]) + 1)


def case(home, old_path, old, path, row):
    old_manifest = verify(old_path, old)
    new_manifest = verify(path, row)
    data = path.read_bytes()
    previous = home / "previous"
    previous.mkdir()
    with old_path.open("rb") as archive:
        for chunk in old["chunks"]:
            block = archive.read(chunk["size"])
            require(sha256(block).hexdigest() == chunk["sha256"], "previous block")
            (previous / chunk["sha256"]).write_bytes(block)
    old_files = {(f["path"], f["sha256"], f["mode"]) for f in old_manifest["files"]}
    same = sum(f["size"] for f in new_manifest["files"]
               if (f["path"], f["sha256"], f["mode"]) in old_files)

    def expanded(manifest, package):
        raw = _json(manifest)
        require(sha256(raw).hexdigest() == package["manifest_digest"], "canonical manifest")
        return len(raw) + sum(f["size"] for f in manifest["files"])

    result = dict(previous_sha256=old["artifact_id"], previous_bytes=old["size"],
                  archive_bytes=len(data), chunks=len(row["chunks"]),
                  previous_expanded_bytes=expanded(old_manifest, old),
                  expanded_bytes=expanded(new_manifest, row),
                  manifest_file_bytes=sum(f["size"] for f in new_manifest["files"]),
                  unchanged_manifest_file_bytes=same)
    full = home / "full"
    with serve(data, "/targets/" + row["filename"]) as (server, url):
        server.mode = "full"
        result["full"] = transfer("full", row, full, home / "empty" / path.name, data, url, server)
        server.mode = "range"
        result["delta"] = transfer("range", row, previous, home / "upgrade" / path.name, data, url, server)
    result["offline"] = transfer("cache", row, full, home / "offline" / path.name, data, url)
    return result


def measure(args):
    previous, old_id, old = source("harborlight", HARBORLIGHT)
    current, new_id, new = source("seawall", args.index_sha256)
    require(new_id != old_id, "distinct releases")
    result = dict(previous_id=old_id, previous_index_sha256=HARBORLIGHT,
                  release_id=new_id, index_sha256=args.index_sha256, platform=HOST,
                  host=platform.platform(), python=platform.python_version(), cases={},
                  source_sha256={p.name: sha256(p.read_bytes()).hexdigest() for p in
                                 (Path(__file__), ROOT/"scripts/m20_transfer_check.py",
                                  ROOT/"b3d/m20_archive.py", ROOT/"b3d/m20_transfer.py")})
    COST.mkdir(parents=True, exist_ok=True)
    path = report_path(args.batch, HOST)
    require(not path.exists(), "batch exists")
    with TemporaryDirectory(prefix="chunks-", dir=COST) as scratch:
        for role in PRODUCTS:
            key = HOST, role
            name = new[key]["filename"]
            folder = Path(scratch) / role
            folder.mkdir()
            result["cases"][role] = case(folder, previous/name, old[key], current/name, new[key])
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(result, stream, indent=2)
        stream.write("\n")
    print(path)


def report_path(batch, host):
    require(re.fullmatch("[a-zA-Z0-9_-]{1,32}", batch), "batch")
    return COST / f"{batch}-{host}.json"


def summarize(args):
    _, old_id, old = source("harborlight", HARBORLIGHT)
    _, new_id, new = source("seawall", args.index_sha256)
    result = dict(previous_id=old_id, release_id=new_id, previous_index_sha256=HARBORLIGHT,
                  index_sha256=args.index_sha256, batch=args.batch, hosts={},
                  scope="Local HTTP loopback, logical file lengths. No extraction, signing, installation or WAN.")
    for host in PLATFORMS:
        raw = report_path(args.batch, host).read_bytes()
        info = json.loads(raw)
        require(info["platform"] == host and info["previous_id"] == old_id and info["release_id"] == new_id
                and info["previous_index_sha256"] == HARBORLIGHT and info["index_sha256"] == args.index_sha256
                and set(info["cases"]) == set(PRODUCTS), host)
        compact = dict(host=info["host"], python=info["python"], report_sha256=sha256(raw).hexdigest(), cases={})
        for name, digest in info["source_sha256"].items():
            require(name in ("m20_cost_delta.py", "m20_transfer_check.py", "m20_archive.py", "m20_transfer.py"),
                    "source path")
            source_path = ROOT / ("scripts" if name in ("m20_cost_delta.py", "m20_transfer_check.py") else "b3d") / name
            require(sha256(source_path.read_bytes()).hexdigest() == digest, name)
        for role, data in info["cases"].items():
            row, base = new[host, role], old[host, role]
            require(row["size"] == data["archive_bytes"] and base["artifact_id"] == data["previous_sha256"],
                    "row")
            existing = {p["sha256"]: p["size"] for p in base["chunks"]}
            target = {p["sha256"]: p["size"] for p in row["chunks"]}
            size = row["size"]
            missing = sum(s for k, s in target.items() if k not in existing)
            for operation, prior, download, addition in (
                ("full", 0, size, size + sum(target.values())),
                ("delta", sum(existing.values()), missing, size + missing),
                ("offline", sum(target.values()), 0, size),
            ):
                obs = data[operation]
                require(obs["downloaded_bytes"] == download and obs["archive_sha256"] == row["artifact_id"]
                        and obs["preexisting_cache_bytes"] == prior and obs["added_bytes"] == addition
                        and obs["final_bytes"] == prior + addition and obs["elapsed_ms"] >= 0 and
                        obs["verified_members"] == data["full"]["verified_members"] > 1, operation)
            compact["cases"][role] = {
                "archive_sha256": row["artifact_id"],
                "archive_bytes": size,
                "chunks": len(row["chunks"]),
                "verified_members": data["full"]["verified_members"],
                "previous_expanded_bytes": data["previous_expanded_bytes"],
                "expanded_bytes": data["expanded_bytes"],
                "member_bytes_excluding_manifest": data["manifest_file_bytes"],
                "unchanged_member_bytes": data["unchanged_manifest_file_bytes"],
                **{key: {field: data[key][field] for field in (
                    "elapsed_ms", "downloaded_bytes", "added_bytes", "final_bytes"
                )} for key in ("full", "delta", "offline")},
            }
        result["hosts"][host] = compact
    path = ROOT / "docs/game/M20_COST_SEAWALL.json"
    if args.write:
        path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf8", newline="\n")
    require(json.loads(path.read_bytes()) == result, "summary")
    print(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("measure", "summarize"))
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--batch", required=True)
    parser.add_argument("--write", action="store_true", help="更新雙平台彙整檔")
    options = parser.parse_args()
    if options.operation == "measure":
        measure(options)
    else:
        summarize(options)
