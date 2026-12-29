"""以全新使用者目錄重開碼頭存檔，記錄 Windows 與 Linux 玩家使用的檔案。"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys

from m20_runtime_trace import COMMANDS, SYSTEM, WINDOWS, digest, parse_events

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d.m20_stage import stage


def require(ok, message):
    if not ok:
        raise ValueError(message)


def environment(home):
    temp = home / "temp"
    temp.mkdir(mode=0o700)
    if WINDOWS:
        system = Path(os.environ["SystemRoot"])
        env = dict(SystemRoot=str(system), WINDIR=str(system), SystemDrive=system.drive,
                   PATH=str(system / "System32"), USERPROFILE=str(home),
                   HOMEDRIVE=home.drive, HOMEPATH=str(home)[len(home.drive):],
                   TEMP=str(temp), TMP=str(temp), APPDATA=str(home / "Roaming"),
                   LOCALAPPDATA=str(home / "Local"))
        keys = ["APPDATA", "LOCALAPPDATA"]
    else:
        env = dict(PATH="/usr/bin:/bin", LANG="C.UTF-8", HOME=str(home), TMPDIR=str(temp),
                   XDG_CONFIG_HOME=str(home / "config"), XDG_DATA_HOME=str(home / "data"),
                   XDG_CACHE_HOME=str(home / "cache"), XDG_STATE_HOME=str(home / "state"))
        keys = [key for key in env if key.startswith("XDG_")]
    for key in keys:
        Path(env[key]).mkdir(mode=0o700)
    return env


def origin(raw, home, product):
    if WINDOWS:
        if raw.lower() == "ntdll.dll":
            return "ntdll_name_only"
        if raw.lower().startswith("\\device\\"):
            return "device"
        raw = raw.removeprefix("\\??\\")
        system = [Path(os.environ["SystemRoot"])]
    else:
        # strace may escape the UTF-8 bytes of a non-ASCII directory as octal.
        raw = re.sub(rb"\\([0-7]{3})", lambda m: bytes([int(m[1], 8)]), raw.encode()).decode()
        system = list(map(Path, ["/etc", "/lib", "/lib64", "/usr/lib", "/usr/share", "/dev", "/proc"]))
    path = Path(raw)
    if not path.is_absolute():
        return "relative"
    if ".." in path.parts:
        return "unclassified"
    if path.is_relative_to(home):
        return "profile"
    if path.is_relative_to(product):
        return "player"
    if any(path.is_relative_to(p) for p in system):
        return "system"
    if path in home.parents:
        return "ancestor"
    if WINDOWS and path == product.parent / "SystemResources/b3d-player.exe.mun":
        return "resource_probe"
    return "unclassified"


def execute(out, exe, tool, lib, name, flags, save=None):
    home = out / ("使用者 " + name)
    home.mkdir(mode=0o700)
    env = environment(home)
    if save:
        shutil.copyfile(save, home / "dock.save")
        if not WINDOWS:
            (home / "dock.save").chmod(0o600)
    log = out / (name + ".log")
    if WINDOWS:
        command = [tool, "-sins", "-hd", "-y", ".", "-G", "-cf", out / "audit.cmd", "-logou", log]
    else:
        command = [tool, "-f", "-yy", "-s", "4096", "-e", "trace=%file,mmap,connect",
                   "-E", "LD_LIBRARY_PATH", "-o", log]
    record = dict(profile=home.name, requested_environment=env.copy(), argv=["--headless", *flags])
    if lib:
        env["LD_LIBRARY_PATH"] = str(lib)
    result = subprocess.run([*command, exe, *record["argv"]], cwd=home, env=env,
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, timeout=180)
    (out / (name + ".stdout")).write_bytes(result.stdout)
    record.update(parse_events(log), code=result.returncode)
    require(result.returncode == int(name == "save") and not record["errors"], f"檢查 {log}")
    payload, = [json.loads(line) for line in result.stdout.splitlines() if line.startswith(b"{")]
    record["result"] = payload
    for key in ("files", "modules"):
        require(record[key], f"{name} 缺少 {key}")
        classified = {item: origin(item, home, exe.parent) for item in record[key]}
        record[key + "_origins"] = classified
        record[key + "_counts"] = dict(Counter(classified.values()))
    require(not any(re.match(r"(lib)?(python|blender)", Path(item).name, re.I)
                    for item in record["modules"]), "載入創作工具")
    require(set(record["modules_counts"]) <= {"ntdll_name_only", "player", "system"},
            f"{name} 有未識別模組")
    require("unclassified" not in record["files_counts"], f"{name} 有未識別檔案")
    require(payload["renderer"]["frames"] == 0 and payload["renderer"]["backend"] == "none",
            "不是無視窗執行")
    obs = payload["observation"]
    require(obs["weather"] == "rain" and obs["dock_enabled"] and obs["dock_showcase"], "碼頭狀態遺失")
    if name == "save":
        require(payload["tick"] == 2800 and payload["saved"] and not payload["loaded"]
                and payload["policy"]["reason"] == "tick_budget" and obs["warehouse_open"]
                and obs["driving"] and obs["stage"] == "equipped", "未在駕車時存檔")
    else:
        require(payload["policy"]["status"] == "completed" and obs["rewards"] == 1
                and obs["returned"] and payload["loaded"] == bool(save), "返港失敗")
    if save:
        require(any(f.endswith("dock.save") for f in record["files"]), "未看到存檔開啟")
        require(digest(home / "dock.save") == digest(save), "存檔副本內容改變")
    return record


def isolated_resume(product, save, report, reference):
    # Keep the dependency tracer outside this run. The game sees only the
    # package, a private state directory and the system libraries from ldd.
    from m20_minimal_host import APP, sandbox
    require(os.getuid() == os.geteuid() != 0, "請使用一般帳戶")
    isolated = report["minimal"] = {}
    prefix, state = sandbox(product.parent, "player", isolated)
    shutil.copyfile(save, state / "dock.save")
    (state / "dock.save").chmod(0o600)
    argv = [APP + "/b3d-player", "--headless", "--load", "dock.save"]
    proc = subprocess.run(prefix + argv, capture_output=True, timeout=180)
    require(proc.returncode == 0, (proc.returncode, proc.stderr[:300], proc.stdout[:300]))
    payload = json.loads(proc.stdout)
    isolated.update(argv=argv, result=payload, uid=os.getuid())
    closure = {Path(path).resolve() for path in isolated["player"]["libraries"]}
    traced = {Path(path).resolve() for run in report["runs"].values() for path in run["modules"]}
    isolated["mapped_outside_ldd"] = sorted(str(p) for p in traced - closure)
    isolated["ldd_not_mapped"] = sorted(str(p) for p in closure - traced)
    require(not isolated["mapped_outside_ldd"], "觀測到超出最小執行庫集合的映射")
    require(payload["loaded"] and payload["tick"] == reference["tick"]
            and payload["digest"] == reference["digest"] and payload["observation"]["rewards"] == 1
            and payload["observation"]["effects"]["digest"] == reference["observation"]["effects"]["digest"]
            and digest(state / "dock.save") == report["save_sha256"], "最小環境重開結果不同")


def exchange(peer, out, exe, tool, lib, report):
    original = json.loads((peer / "report.json").read_bytes())
    expected = "linux-x64" if WINDOWS else "windows-x64"
    require(original["passed"] and original["platform"] == expected and
            original["index_sha256"] == report["index_sha256"] and
            original["release_id"] == report["release_id"], "另一平台的驗收版本不符")
    save = peer / "使用者 save/dock.save"
    require(digest(save) == original["save_sha256"], "另一平台的存檔已改變")
    report.update(origin_platform=expected, save_sha256=original["save_sha256"])
    record = execute(out, exe, tool, lib, "exchange", ["--load", "dock.save"], save)
    report["runs"]["exchange"] = record
    base = original["runs"]["base"]["result"]
    end = record["result"]
    require(digest(save) == original["save_sha256"] and base["tick"] == end["tick"]
            and base["digest"] == end["digest"]
            and base["observation"]["effects"]["digest"] == end["observation"]["effects"]["digest"],
            "跨平台存檔或結果不符")
    return end


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tool", type=Path, required=True, help="x64 CDB or strace")
    parser.add_argument("--trace-lib", type=Path, help="Shared libraries for strace only")
    parser.add_argument("--peer", type=Path, help="另一次驗收，僅接手另一平台剛才產生的碼頭存檔")
    args = parser.parse_args()
    if WINDOWS and args.trace_lib:
        parser.error("--trace-lib 僅適用 Linux")
    tool = args.tool.resolve(strict=True)
    lib = args.trace_lib.resolve(strict=True) if args.trace_lib else None
    if not WINDOWS:
        require(os.getuid() == os.geteuid() != 0 and Path("/usr/bin/bwrap").is_file(),
                "Linux 需使用一般帳戶及 bubblewrap")
    index = args.index.resolve(strict=True)
    require(digest(index) == args.index_sha256, "發行索引摘要不符")
    data = json.loads(index.read_bytes())
    row, = [r for r in data["packages"] if r["platform"] == SYSTEM and r["product"] == "player"]
    archive = index.parent / row["filename"]
    out = args.output.resolve()
    require(not out.is_relative_to(index.parent), "輸出位置必須在封裝目錄外")
    out.mkdir(parents=True, mode=0o700, exist_ok=False)
    product = out / "離線 玩家" / "player"
    stage(index, args.index_sha256, row, archive, product)
    exe = product / ("b3d-player.exe" if WINDOWS else "b3d-player")
    if WINDOWS:
        (out / "audit.cmd").write_text(COMMANDS, encoding="ascii")
    report = dict(passed=False, clean_host_verified=False, platform=SYSTEM, os=platform.platform(),
                  release_id=data["release_id"], index_sha256=args.index_sha256, package=row,
                  requirements=json.loads((product / "manifest.json").read_bytes())["system_requirements"],
                  executable_sha256=digest(exe), tool_sha256=digest(tool), runs={})
    runs = report["runs"]
    try:
        if args.peer:
            end = exchange(args.peer, out, exe, tool, lib, report)
            stage(index, args.index_sha256, row, archive, product)
            report["passed"] = True
            print(SYSTEM, end["tick"], end["digest"])
            return
        runs["base"] = execute(out, exe, tool, lib, "base", ["--dock"])
        runs["save"] = execute(out, exe, tool, lib, "save", ["--dock", "--ticks", "2800", "--save", "dock.save"])
        save = out / "使用者 save/dock.save"
        report["save_sha256"] = digest(save)
        runs["resume"] = execute(out, exe, tool, lib, "resume", ["--load", "dock.save"], save)
        require(report["save_sha256"] == digest(save), "原始存檔內容改變")
        base, resumed = [runs[key]["result"] for key in ("base", "resume")]
        require(base["tick"] == resumed["tick"] and base["digest"] == resumed["digest"]
                and base["observation"]["effects"]["digest"] == resumed["observation"]["effects"]["digest"],
                "重開後終態或物理摘要不同")
        if not WINDOWS:
            isolated_resume(product, save, report, base)
        stage(index, args.index_sha256, row, archive, product)
        report["passed"] = True
        print(SYSTEM, base["tick"], base["digest"])
    finally:
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
