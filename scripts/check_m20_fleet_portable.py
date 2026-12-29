"""以解壓後的 b3d-fleet 和原包專服執行三組不同步進與重送。"""
import argparse
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile


def require(ok, message):
    if not ok:
        raise ValueError(message)


def snapshots(root):
    with closing(sqlite3.connect((root / "fleet.db").as_uri() + "?mode=ro", uri=True)) as db:
        groups = {}
        for gid, blob, digest in db.execute("SELECT gid,checkpoint,checksum FROM shards"):
            require(sha256(blob).hexdigest() == digest, "invalid checkpoint")
            worlds = json.loads(blob)["state"]["worlds"]
            begin = gid * 32
            names = {f"world-{i}" for i in range(begin, min(begin+32, 65))}
            require(names == set(worlds) and all(not w["active"] for w in worlds.values()), "active or missing")
            groups[gid] = (digest, {w["tick"] for w in worlds.values()})
        require(set(groups) == {0, 1, 2}, "missing shard")
        return groups


def verify(tmp, options):
    system = "windows-x64" if os.name == "nt" else "linux-x64"
    folder = options.folder
    product = folder / f"b3d-fleet-{system}.zip"
    manifest = json.loads((folder / "manifest.json").read_bytes())["products"][product.name]
    require(sha256(product.read_bytes()).hexdigest() == manifest["sha256"], "tool digest")
    require(sha256(options.index.read_bytes()).hexdigest() == options.index_sha256, "server index digest")
    rid = json.loads(options.index.read_bytes())["release_id"]
    exe = tmp / "b3d-fleet" / ("b3d-fleet.exe" if os.name == "nt" else "b3d-fleet")
    with ZipFile(product) as bundle:
        require(len(bundle.infolist()) == manifest["files"], "missing files")
        bundle.extractall(tmp)
        if os.name != "nt":
            exe.chmod(bundle.getinfo("b3d-fleet/b3d-fleet").external_attr >> 16 & 0o777)
    require(sha256(exe.read_bytes()).hexdigest() == manifest["executable_sha256"], "entry digest")
    build = exe.parent / "build.json"
    require(sha256(build.read_bytes()).hexdigest() == manifest["build_sha256"], "build digest")
    for name, expected in json.loads(build.read_bytes())["files"].items():
        require(sha256((exe.parent / name).read_bytes()).hexdigest() == expected, name)
    keep = ("SystemRoot", "WINDIR", "TEMP", "TMP", "LANG", "PROCESSOR_ARCHITECTURE", "PROCESSOR_ARCHITEW6432")
    env = {k: os.environ[k] for k in keep if k in os.environ}
    empty = tmp / "empty"
    empty.mkdir()
    env["PATH"] = str(empty)
    root = tmp / "private"
    calls = 0

    def call(*args):
        nonlocal calls
        calls += 1
        command = [exe, "--root", root, *args] if args[0] != "capabilities" else [exe, *args]
        p = subprocess.run(command, cwd=empty, capture_output=True, timeout=120, env=env)
        require(p.returncode == 0, (p.stdout, p.stderr))
        response = json.loads(p.stdout)
        if args[0] == "capabilities":
            return response
        require(response["success"], response)
        return response["result"]

    require(call("capabilities") == json.loads(build.read_bytes())["capabilities"], "missing CLI")
    meta = call("init", "--index", options.index.resolve(), "--index-sha256", options.index_sha256,
                "--count", "65", "--workers", "2")
    require((meta["release_id"], meta["worlds"], meta["groups"], meta["workers"]) == (rid, 65, 3, 2), meta)
    jobs = []
    for key, ticks, targets, expected in [
            ("first", 3, [], [3, 3, 3]), ("middle", 2, range(32, 64), [3, 5, 3]), ("tail", 4, [64], [3, 5, 7])]:
        args = ["run", "--key", key, "--expected-release-id", rid, "--ticks", str(ticks)]
        for i in targets:
            args.extend(["--target", f"world-{i}"])
        if not targets:
            partial = call(*args, "--max-groups", "1")
            require((partial["succeeded"], partial["pending"]) == (32, 33), partial)
        result = call(*args)
        require(result["succeeded"] == (len(targets) or 65) and
                result["dispatched_groups"] == (1 if targets else 2), result)
        before = snapshots(root)
        require(all(before[g][1] == {tick} for g, tick in enumerate(expected)), before)
        repeat = call(*args)
        require(repeat["dispatched_groups"] == 0 and repeat["succeeded"] == result["succeeded"]
                and before == snapshots(root), "replay changed checkpoint")
        jobs.append(dict(key=key, selected=result["succeeded"], ticks=ticks,
                         group_ticks=expected, replay_dispatched_groups=repeat["dispatched_groups"],
                         replay_checkpoint_unchanged=True))
    seen = []
    for cursor in range(0, 65, 13):
        page = call("inspect", "--limit", "13", "--cursor", str(cursor))
        require(page["next_cursor"] == (cursor+13 if cursor < 52 else None), page)
        seen.extend((row["target"], row["group"], row["tick"]) for row in page["items"])
    require(seen == [(f"world-{i}", i//32, [3, 5, 7][i//32]) for i in range(65)], "page mismatch")
    return dict(platform=system, archive=product.name, **manifest, **meta, cli_calls=calls, jobs=jobs,
                path_empty_directory=True, first_pending=partial["pending"], inactive_groups=3,
                verified_pages=5, verified_worlds=len(seen), passed=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("index", type=Path)
    parser.add_argument("index_sha256")
    parser.add_argument("output", type=Path)
    options = parser.parse_args()
    with TemporaryDirectory(prefix="fleet package ") as scratch:
        report = verify(Path(scratch).resolve(), options)
    with options.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2)
        stream.write("\n")
    print(report["archive"], report["sha256"], report["verified_worlds"])
