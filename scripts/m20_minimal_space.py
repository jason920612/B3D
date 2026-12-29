"""A07: exercise native free-space preflight on a private, size-limited Linux tmpfs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile


CAPACITY = 32 * 1024 * 1024
ARCHIVE = "b3d-player-linux-x64.tar.gz"
ROOT = Path("/disk/臨時 安裝")
SAVE = Path("/tmp/progress.save")


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def available():
    fs = os.statvfs("/disk")
    return fs.f_bavail * fs.f_frsize


def prepare(label):
    base = Path("/") / label
    pin = json.loads((base / "preview.json").read_bytes())
    index = base / "index.json"
    archive = base / ARCHIVE
    check(sha(index) == pin["evidence_sha256"]["packages/index.json"], label)
    data = json.loads(index.read_bytes())
    check(data["release_id"] == pin["release_id"], label)
    row = next(p for p in data["packages"] if p["filename"] == ARCHIVE)
    check(sha(archive) == row["artifact_id"] == pin["artifacts"][ARCHIVE], label)
    dest = Path("/tmp") / label
    with tarfile.open(archive) as package:
        check(all(f.isreg() or f.isdir() for f in package), label)
        package.extractall(dest, filter="data")
    return dict(product="player", platform="linux-x64", index_path=str(index),
                trusted_index_sha256=sha(index), release_id=data["release_id"], source=str(dest))


def snapshot():
    base = ROOT / ".b3d-install"
    return {str(p.relative_to(base)): sha(p) if p.is_file() else "directory"
            for p in sorted(base.rglob("*"))}


def inside():
    # Never reserve storage until both private mounts have been checked.
    mounts = Path("/proc/self/mountinfo").read_text().splitlines()
    for folder in ("/disk", "/tmp"):
        mount, = [line for line in mounts if line.split()[4] == folder]
        stat = os.statvfs(folder)
        check(" - tmpfs " in mount and stat.f_blocks * stat.f_frsize == CAPACITY, mount)
    check(os.geteuid() == os.getuid() != 0 and available() == CAPACITY, "private mount")
    os.umask(0o077)
    old, new = prepare("old"), prepare("new")
    old_id, new_id = old["release_id"], new["release_id"]
    tool = Path(new["source"]) / "b3d-install"
    report = dict(uid=os.getuid(), capacity=CAPACITY, installer_sha256=sha(tool), calls=[])
    reference = json.loads(Path("/new/preview.json").read_bytes())["mission_digest"]

    def install(label, params=None, code=0):
        op = "game.install.update" if params else "game.install.inspect"
        q = dict(protocol="1.0", request_id=label, operation=op, targets=[str(ROOT)],
                 parameters=params or {}, options=dict(idempotency_key=label))
        p = subprocess.run([tool, "--json"], input=json.dumps(q).encode(),
                           capture_output=True, timeout=90)
        check(p.returncode == code, (label, p.returncode, p.stdout[:500], p.stderr[:300]))
        response = json.loads(p.stdout)
        report["calls"].append(dict(request=q, code=p.returncode, response=response))
        if code:
            check(not response["success"] and response["error"]["code"] == "RESOURCE_EXHAUSTED",
                  response)
            return response["error"]["details"]["items"][0]["error"]["details"]
        item = response["result"]["items"][0]
        check(response["success"] and all(v["verified"] for v in item["versions"].values()), item)
        return item

    def play(item, save=False):
        player = Path(item["versions"][item["current"]]["path"]) / "b3d-player"
        cmd = [str(player), "--headless", "--ticks", "300" if save else "36000",
               "--save" if save else "--load", str(SAVE)]
        p = subprocess.run(cmd, capture_output=True, timeout=90)
        check(p.returncode == int(save), (p.returncode, p.stderr, p.stdout[:500]))
        data = json.loads(p.stdout)
        if save:
            check(data["saved"] and data["tick"] == 300 and data["policy"]["reason"] == "tick_budget",
                  "save")
        else:
            check(data["loaded"] and data["tick"] == 5207 and data["policy"]["status"] == "completed"
                  and data["digest"] == reference and data["observation"]["returned"], "reopen")
        report["calls"].append(dict(command=cmd, code=p.returncode, release_id=item["current"],
                                    tick=data["tick"], digest=data["digest"], save_sha256=sha(SAVE)))

    first = install("first", dict(old, expected_release_id=None))
    check(first["current"] == old_id, "first")
    play(first, save=True)
    saved = sha(SAVE)
    before = snapshot()
    update = dict(new, expected_release_id=old_id)
    with Path("/disk/reserved").open("xb") as reservation:
        os.posix_fallocate(reservation.fileno(), 0, CAPACITY // 2)
        limited = available()
        short = install("upgrade", update, 6)
        check(short["available_bytes"] == limited < short["required_bytes"], short)
        kept = install("inspect-short")
        check(kept["current"] == old_id and list(kept["versions"]) == [old_id]
              and kept["retained"] == [] and snapshot() == before and sha(SAVE) == saved, "old files")
        play(kept)
        check(sha(SAVE) == saved and snapshot() == before, "old save")
        reservation.truncate(0)
        ample = available()
        check(ample == limited + CAPACITY // 2 and ample >= short["required_bytes"], ample)
        install("upgrade", update)
        recovered = install("inspect-retry")
        check(recovered["current"] == new_id and set(recovered["versions"]) == {old_id, new_id},
              "retry")
        play(recovered)
        check(sha(SAVE) == saved, "new save")
    report.update(passed=True, limited=limited, required=short["required_bytes"], ample=ample,
                  snapshot=before, save_sha256=saved)
    print(json.dumps(report))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="New output file")
    args = parser.parse_args()
    check(not args.report.exists() and os.getuid() != 0, "new file and regular user required")
    root = Path(__file__).resolve().parents[1]
    cmd = ["/usr/bin/bwrap", "--unshare-all", "--cap-drop", "ALL", "--die-with-parent",
           "--new-session", "--clearenv", "--ro-bind", "/usr", "/usr",
           "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
           "--proc", "/proc", "--dev", "/dev", "--ro-bind", str(Path(__file__).resolve()), "/check.py",
           "--size", str(CAPACITY), "--tmpfs", "/disk", "--size", str(CAPACITY), "--tmpfs", "/tmp",
           "--chdir", "/tmp"]
    for label, name in (("old", "M20_PREVIEW_67d3b968.json"), ("new", "M20_PREVIEW.json")):
        preview = root / "docs/game" / name
        release = json.loads(preview.read_bytes())["release_id"]
        source = root / "dist" / ("B3D-M20-preview-" + release[:8])
        for src, dst in ((preview, "preview.json"), (source / "index.json", "index.json"),
                         (source / ARCHIVE, ARCHIVE)):
            cmd.extend(["--ro-bind", str(src), f"/{label}/{dst}"])
    cmd.extend(["--", "/usr/bin/python3", "-I", "-B", "/check.py", "--inside"])
    result = json.loads(subprocess.check_output(cmd, timeout=240))
    check(result["passed"], "sandbox")
    result["sandbox"] = cmd
    with args.report.open("x", encoding="utf8") as output:
        json.dump(result, output, indent=2, ensure_ascii=False)
        output.write("\n")
    print({k: result[k] for k in ("passed", "limited", "required", "ample", "save_sha256")})


if __name__ == "__main__":
    if sys.argv[1:] == ["--inside"]:
        inside()
    else:
        main()
