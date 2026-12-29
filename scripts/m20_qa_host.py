"""Run the four local M20 offline host cases. Never replace an existing report."""
import argparse
import hashlib
import json
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


SCRIPTS = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
SYSTEM = "windows-x64" if WINDOWS else "linux-x64"
SHORT = "win" if WINDOWS else "linux"
BACKENDS = ("d3d12", "vulkan") if WINDOWS else ("vulkan",)
NEGATIVE = {"index": "index", "archive": "verify-player"}
RPC = ("start", "mismatch", "join", "step", "inspect", "stop")
HEX = re.compile("[0-9a-f]{64}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def checksums(path):
    records = {}
    for line in path.read_text(encoding="ascii").splitlines():
        value, name = line.split("  ", 1)
        require(HEX.fullmatch(value) and re.fullmatch(r"[\w.-]+", name, re.ASCII)
                and name not in records and name not in (".", ".."), path)
        records[name] = value
    return records


def verify_files(folder, case):
    names = {"os.txt", "index.json", "report.json"}
    if case not in NEGATIVE:
        names.update(("commands.txt", "server-manifest.json", "server-modules.txt", "binaries.txt"))
        names.update(f"{op}.{ext}" for op in RPC for ext in ("request", "stderr", "json"))
    if case == "both":
        names.update(("player-manifest.json", "route.jsonl", "progress.save", "progress.save.lock"))
        labels = ["capabilities", "reference", "partial", "restored"]
        for api in BACKENDS:
            labels.extend((api, api+"-restore"))
            names.update(f"{api}.{ext}" for ext in ("save", "save.lock", "bmp", "bmp.lock"))
        names.update(f"{label}.{ext}" for label in labels for ext in ("stderr", "json"))
    files = list(folder.iterdir())
    require({f.name for f in files} == names | {"SHA256SUMS"} and
            all(f.is_file() and f.resolve() == f for f in files), f"incomplete evidence: {folder}")
    require(checksums(folder/"SHA256SUMS") == {n: digest(folder/n) for n in names},
            f"bad evidence checksum: {folder}")
    require(all((folder/n).stat().st_size for n in names if not n.endswith((".lock", ".stderr"))),
            f"empty evidence: {folder}")


def verify_server(folder, index):
    replies = {}
    for op in RPC:
        req, reply = read(folder/(op+".request")), read(folder/(op+".json"))
        verb = "join" if op == "mismatch" else op
        require(req["operation"] == "game.net."+verb and
                req["request_id"] == reply["request_id"] == "host-"+op and
                reply["success"] is (op != "mismatch"), op)
        replies[op] = reply
    require(replies["start"]["result"]["items"][0]["handshake"] == index["compatibility"]["network"],
            "server handshake")
    mismatch = replies["mismatch"]["error"]
    require(mismatch["code"] == "REVISION_CONFLICT" and
            mismatch["details"]["differences"]["simulation_digest"]["received"] == "wrong" and
            replies["join"]["result"]["items"][0]["ready"] and replies["stop"]["result"]["shutdown"],
            "server admission or stop")
    worlds = replies["inspect"]["result"]["items"]
    require([(w["instance_id"], w["tick"], w["active_players"]) for w in worlds] ==
            [("island", 12, 1), ("control", 0, 0)], "world isolation")
    banned = (r"^(user32\.|gdi32|d3d|dxgi\.|vulkan|winmm\.|xaudio|opengl32\.)" if WINDOWS else
              r"/lib(X11|wayland|SDL|asound|pulse|vulkan|GL\.)")
    require(not re.search(banned, (folder/"server-modules.txt").read_text(encoding="utf-8"), re.I | re.M),
            "server dependencies")


def verify_player(folder, endpoint):
    ref = read(folder/"reference.json")
    obs = ref["observation"]
    require(HEX.fullmatch(endpoint) and ref["digest"] == endpoint and ref["tick"] == 5207 and
            ref["renderer"]["backend"] == "none" and ref["policy"]["status"] == "completed" and
            obs["beacon"] and obs["returned"] and obs["rewards"] == 1 and len(obs["landmarks"]) == 7,
            "headless reference")
    saved, restored = read(folder/"partial.json"), read(folder/"restored.json")
    require(saved["saved"] and saved["policy"]["reason"] == "tick_budget" and saved["policy"]["steps"] == 300
            and restored["loaded"] and restored["digest"] == endpoint and restored["tick"] == 5207
            and restored["observation"]["rewards"] == 1, "player save")
    for api in BACKENDS:
        run = read(folder/(api+".json"))
        gfx = run["renderer"]
        loaded = read(folder/(api+"-restore.json"))
        require(gfx["backend"] == api and not gfx["fallbacks"] and gfx["frames"] > 1 and
                gfx["capture"]["hud"] and gfx["capture"]["sha256"] == digest(folder/(api+".bmp"))
                and run["replayed"] and run["saved"] and loaded["loaded"]
                and run["digest"] == loaded["digest"] == endpoint, api)


def verify(folder, case, index, pin, products):
    verify_files(folder, case)
    report = read(folder/"report.json")
    negative = case in NEGATIVE
    expected = dict(schema="b3d.host.1", platform=SYSTEM, mode="player" if negative else case,
                    release_id="" if case == "index" else index["release_id"],
                    index_sha256="0"*64 if case == "index" else pin,
                    mission_digest=report["mission_digest"] if case == "both" else "",
                    server_ticks=None if negative else [12, 0], stage=NEGATIVE.get(case, "done"))
    require(digest(folder/"index.json") == pin and report["passed"] is not negative and
            report["clean_host_verified"] is False and report["graphics"] is (case == "both")
            and all(report[k] == v for k, v in expected.items()), f"{case} identity: {folder}")
    if not negative:
        binaries = {}
        for role in (("server", "player") if case == "both" else ("server",)):
            manifest = folder/(role+"-manifest.json")
            require(digest(manifest) == products[role]["manifest_digest"], manifest)
            hashes = {f["path"]: f["sha256"] for f in read(manifest)["files"]}
            for name in (("player", "client") if role == "player" else ("server",)):
                exe = "b3d-"+name+(".exe" if WINDOWS else "")
                binaries[exe] = hashes[exe]
        require(checksums(folder/"binaries.txt") == binaries, "executables")
        exits = [int(s.rsplit(" => ", 1)[1]) for s in (folder/"commands.txt").read_text("utf8").splitlines()]
        player = [0, 0, 1, 0] + [0, 0]*len(BACKENDS) if case == "both" else []
        require(exits == player + [0, 5, 0, 0, 0, 0], "host command results")
        verify_server(folder, index)
        if case == "both":
            verify_player(folder, report["mission_digest"])
    return digest(folder/"report.json")


def run(packages, dest, case, pin, index, products):
    # Each run owns its scratch space, including the intentionally empty archive.
    with TemporaryDirectory(prefix="b3d-host-") as temp:
        work = Path(temp).resolve()
        src = packages
        if case == "archive":
            src = work/"invalid"
            src.mkdir()
            shutil.copyfile(packages/"index.json", src/"index.json")
            (src/products["player"]["filename"]).touch(exist_ok=False)
        output = work/"run"
        trusted = "0"*64 if case == "index" else pin
        mode = "player" if case in NEGATIVE else case
        if WINDOWS:
            cmd = ["pwsh.exe", "-NoProfile", "-NonInteractive", "-File", SCRIPTS/"m20_host.ps1",
                   "-Packages", src, "-TrustedIndexSha256", trusted, "-OutputDirectory", output, "-Mode", mode]
        else:
            cmd = ["bash", SCRIPTS/"m20_host.sh", src, trusted, output, mode]
        if case == "both":
            cmd.append("-Graphics" if WINDOWS else "--graphics")
        result = subprocess.run(cmd, capture_output=True)
        if result.returncode != int(case in NEGATIVE):
            sys.stderr.buffer.write(result.stdout + result.stderr)
            raise RuntimeError(f"{case}: unexpected exit {result.returncode}")
        verify(output/"evidence", case, index, pin, products)
        # copytree requires a new destination. Concurrent runs cannot replace earlier evidence.
        shutil.copytree(output/"evidence", dest, copy_function=shutil.copyfile)
        return verify(dest, case, index, pin, products)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--index-sha256", required=True, type=str.lower)
    args = parser.parse_args()
    require((WINDOWS or sys.platform == "linux") and platform.machine().lower() in ("amd64", "x86_64"),
            "requires Windows or Linux x64")
    base = args.candidate.resolve(strict=True)
    packages, pin = base/"packages", args.index_sha256
    path = packages/"index.json"
    require(path.resolve() == path and HEX.fullmatch(pin) and digest(path) == pin, "index SHA-256")
    index = read(path)
    require(HEX.fullmatch(index["release_id"]) and index["external_distribution"] is False, "preview only")
    products = {}
    for role in ("server", "player"):
        name = f"b3d-{role}-{SYSTEM}." + ("zip" if WINDOWS else "tar.gz")
        row, = (r for r in index["packages"] if r["filename"] == name)
        archive = packages/name
        require(archive.resolve() == archive and row["product"] == role and row["platform"] == SYSTEM and
                digest(archive) == row["artifact_id"], name)
        products[role] = row
    cases = {"server": base/("host-server-"+SHORT),
             **{key: base/"host-negative"/f"test-{SHORT}-{key}"/"evidence" for key in NEGATIVE},
             "both": base/("host-"+SHORT)}
    results = {}
    for case, folder in cases.items():
        require(folder.resolve() == folder, f"linked evidence path: {folder}")
        if folder.exists():
            results[case] = dict(reused=True, sha256=verify(folder, case, index, pin, products))
    for case, folder in cases.items():
        if case not in results:
            results[case] = dict(reused=False, sha256=run(packages, folder, case, pin, index, products))
    print(json.dumps(dict(platform=SYSTEM, release_id=index["release_id"], results=results)))


if __name__ == "__main__":
    main()
