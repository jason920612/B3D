"""從 Windows 驗收本機候選的兩端原生玩家、跨平台存檔與圖形重播。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


SCRIPTS = Path(__file__).resolve().parent
FOLDERS = ("cross-builtin", "cross-edited", "route-win", "route-linux")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_player(candidate, index, system):
    platform = system + "-x64"
    row, = (r for r in index["packages"] if r["platform"] == platform and r["product"] == "player")
    folder = candidate / "離線 測試" / platform / "player"
    filename = "b3d-player.exe" if system == "windows" else "b3d-player"
    raw = (folder / "manifest.json").read_bytes()
    require(hashlib.sha256(raw).hexdigest() == row["manifest_digest"], platform + " manifest")
    entry, = (f for f in json.loads(raw)["files"] if f["path"] == filename)
    require(digest(folder / filename) == entry["sha256"], platform + " player")
    require(digest(candidate / "packages" / row["filename"]) == row["artifact_id"], platform + " archive")
    return folder / filename


def check_reports(candidate, release_id, players, save_sha):
    reports = {name: json.loads((candidate / name / "report.json").read_bytes()) for name in FOLDERS}
    require(all(report["passed"] for report in reports.values()), "incomplete route checks")
    for name, route, ticks, source in (("cross-builtin", "builtin", 5207, None),
                                       ("cross-edited", "moved-door", 4905, save_sha)):
        report = reports[name]
        require(report["route"] == route and report["ticks"] == ticks and
                report["v1_sha256"] == source and not report["issues"], name)
        endpoint = report["results"]["windows"]["digest"]
        for dest, src in (("windows", "linux"), ("linux", "windows")):
            for key in (dest, src + "-to-" + dest):
                row = report["results"][key]
                require(row["code"] == 0 and row["digest"] == endpoint and
                        row["binary_sha256"] == players[dest], name + " " + key)
    mission = reports["cross-builtin"]["results"]["windows"]["digest"]
    require(reports["cross-edited"]["results"]["windows"]["digest"] != mission, "edited route")
    frames = {}
    for name, system, backends in (("route-win", "windows", ("d3d12", "vulkan")),
                                   ("route-linux", "linux", ("vulkan",))):
        report = reports[name]
        require(report["release_id"] == release_id and report["executable"] == players[system], name)
        runs = report["runs"]
        require(runs["reference"]["digest"] == mission and runs["reference"]["tick"] == 5207, name)
        for backend in backends:
            gfx = runs[backend]["renderer"]
            require(gfx["backend"] == backend and gfx["frames"] > 1 and not gfx["fallbacks"] and
                    runs[backend]["digest"] == runs[backend + "-restore"]["digest"] == mission and
                    digest(candidate / name / (backend + ".bmp")) == gfx["capture"]["sha256"],
                    name + " " + backend)
            frames[system + "-" + backend] = gfx["frames"]
    print(json.dumps(dict(passed=True, release_id=release_id, mission_digest=mission, frames=frames)))


def run(args):
    require(os.name == "nt", "請從 Windows 啟動，指定 WSL Linux 發行版。")
    candidate = args.candidate.resolve(strict=True)
    for name in FOLDERS:
        if os.path.lexists(candidate / name):
            raise FileExistsError(candidate / name)
    index_path = candidate / "packages" / "index.json"
    raw = index_path.read_bytes()
    pin = args.index_sha256.lower()
    require(re.fullmatch(r"[0-9a-f]{64}", pin) and hashlib.sha256(raw).hexdigest() == pin,
            "index SHA-256 mismatch")
    index = json.loads(raw)
    require(index["external_distribution"] is False, "expected local preview")
    paths = {system: check_player(candidate, index, system) for system in ("windows", "linux")}
    players = {system: digest(path) for system, path in paths.items()}
    sessions = args.sessions.resolve(strict=True)
    saves = [path for path in (sessions / "compare" / "v1", sessions / "v1") if path.is_file()]
    require(len(saves) == 1, "請指定含唯一 compare/v1 或 v1 的舊版存檔來源目錄。")
    save = saves[0]
    initial = json.loads(save.read_bytes())
    state = initial["session"]
    require(initial["format"] == "island.save.1" and state["tick"] == 300 and
            state["stage"] == "equipped" and state["door_bindings"]["tower_door"]["center_m"][0] == 606,
            "需要第一版第 300 步的移門存檔。")
    save_sha = digest(save)
    python = [sys.executable, "-X", "utf8", "-B"]
    wsl = ["wsl", "-d", args.distro, "--exec"]

    def linux_path(path):
        return subprocess.check_output([*wsl, "wslpath", "-a", "-u", str(path)]).decode().strip()

    route = SCRIPTS / "m20_player_route.py"
    linux = [*wsl, "python3", "-B", linux_path(route), linux_path(candidate),
             linux_path(candidate / "route-linux")]
    cross = [*python, SCRIPTS / "m20_save_replay.py", "--windows", paths["windows"],
             "--linux", linux_path(paths["linux"]), "--distro", args.distro]
    subprocess.run([*cross, "--builtin", "--output", candidate / "cross-builtin"], check=True)
    subprocess.run([*cross, "--save", save, "--output", candidate / "cross-edited"], check=True)
    # 錯開兩端的視窗初始化。保留每個子程序輸出的原始報告。
    windows = [*python, route, candidate, candidate / "route-win"]
    with subprocess.Popen(windows) as job:
        try:
            job.wait(timeout=25)
        except subprocess.TimeoutExpired:
            pass
        if job.returncode not in (None, 0):
            raise subprocess.CalledProcessError(job.returncode, windows)
        subprocess.run(linux, check=True)
    if job.returncode:
        raise subprocess.CalledProcessError(job.returncode, windows)
    require(digest(index_path) == pin and digest(save) == save_sha, "input changed during validation")
    check_reports(candidate, index["release_id"], players, save_sha)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--sessions", required=True, type=Path,
                        help="舊版移門存檔目錄，例如 .runtime/m20/save（含 compare/v1）。")
    parser.add_argument("--distro", default="Ubuntu")
    try:
        run(parser.parse_args())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"{exc}\n")
