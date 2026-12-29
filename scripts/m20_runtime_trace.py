"""Audit unpacked M20 player/server runs with x64 CDB or Linux strace."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import tempfile
import time

WINDOWS = os.name == "nt"
SYSTEM = "windows-x64" if WINDOWS else "linux-x64"

# x64 OBJECT_ATTRIBUTES.ObjectName is a pointer to UNICODE_STRING.
COMMANDS = r'''bp ntdll!NtCreateFile ".printf \"OPEN NtCreateFile %msu\\n\",poi(@r8+0x10);gc"
bp ntdll!NtOpenFile ".printf \"OPEN NtOpenFile %msu\\n\",poi(@r8+0x10);gc"
bu user32!CreateWindowExW ".echo CALL CreateWindowExW;gc"
bu user32!ShowWindow ".printf \"CALL ShowWindow %p %d\\n\",@rcx,@edx;gc"
bu winmm!waveOutOpen ".echo CALL waveOutOpen;gc"
bu d3d12!D3D12CreateDevice ".echo CALL D3D12CreateDevice;gc"
bu vulkan_1!vkCreateDevice ".echo CALL vkCreateDevice;gc"
bl
g
'''


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verified(base, index, role):
    row, = [r for r in index["packages"] if r["platform"] == SYSTEM and r["product"] == role]
    folder = base / "離線 測試" / SYSTEM / role
    manifest = folder / "manifest.json"
    if digest(manifest) != row["manifest_digest"]:
        raise ValueError(f"Manifest changed: {manifest}")
    data = json.loads(manifest.read_bytes())
    exe = folder / ("b3d-" + role + (".exe" if WINDOWS else ""))
    expected, = [r["sha256"] for r in data["files"] if r["path"] == exe.name]
    if exe.is_symlink() or digest(exe) != expected:
        raise ValueError(f"Executable changed: {exe}")
    shaders = {r["path"]: r["sha256"] for r in data["files"] if r["path"].startswith("shaders/")}
    for name, checksum in shaders.items():
        path = folder / name
        if path.is_symlink() or not path.resolve().is_relative_to(folder) or digest(path) != checksum:
            raise ValueError(f"Shader changed: {name}")
    return exe, dict(sha256=expected, manifest_digest=row["manifest_digest"], build_id=data["build_id"],
                     shaders=shaders)


def parse_events(path):
    log = path.read_text(encoding="utf-16" if WINDOWS else "utf-8", errors="replace")
    if WINDOWS:
        modules = re.findall(r"^ModLoad: \S+ \S+\s+(.+)$", log, re.M)
        calls = re.findall(r"^CALL (.+)$", log, re.M)
        files = re.findall(r"^OPEN \w+ (.+)$", log, re.M)
        errors = [s for s in log.splitlines() if "Couldn't resolve" in s or "Syntax error" in s]
        devices = [s for s in files if s.lower().startswith("\\device\\")]
    else:
        modules = re.findall(r"mmap\(.*?PROT_EXEC.*?\d+<([^>]+)>.*? = 0x", log)
        files = re.findall(r"\bopen(?:at2?)?\(.*? = \d+<([^<>]+)(?:<[^>]+>)?>", log)
        calls = re.findall(r"^.*?\bconnect\(.*$", log, re.M)
        devices = [s for s in files if s.startswith("/dev/")]
        errors = []
    return dict(modules=sorted(set(modules)), files=sorted(set(files)), devices=sorted(set(devices)),
                calls=calls, errors=errors, log=path.name, log_sha256=digest(path))


def exercise_server(proc, exe, root, record):
    deadline = time.monotonic() + 60
    while not (root / "network/endpoint.json").is_file():
        if proc.poll() is not None or time.monotonic() > deadline:
            raise RuntimeError("Server did not start")
        time.sleep(.05)
    record["requests"] = []

    def rpc(verb, targets=("island", "control"), **params):
        request = dict(protocol="1.0", operation="game.net." + verb, request_id="audit-" + verb,
                       targets=targets, parameters=params)
        result = subprocess.run([exe, "--root", root, "--request"], input=json.dumps(request).encode()+b"\n",
                                capture_output=True, timeout=30, cwd=root)
        answer = json.loads(result.stdout)
        if not answer["success"]:
            raise RuntimeError(answer["error"]["code"])
        items = answer["result"]["items"]
        record["requests"].append(dict(request=request, ticks=[item.get("tick") for item in items]))
        return items
    try:
        rpc("start", profile="island", seed=1)
        rpc("step", ["island"], ticks=12)
        record["ticks"] = [item["tick"] for item in rpc("inspect")]
    finally:
        rpc("stop")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="Fresh directory outside unpacked packages")
    parser.add_argument("--tool", type=Path, help="Path to x64 cdb.exe or strace")
    parser.add_argument("--window", action="store_true", help="Also play a 120-tick replay in a real window")
    parser.add_argument("--backend", choices=["d3d12", "vulkan"], action="append",
                        help="Trace a distinct window replay and capture per named backend (repeatable)")
    args = parser.parse_args()
    base = args.candidate.resolve()
    out = args.output.resolve()
    if out.is_relative_to(base / "離線 測試") or out.is_relative_to(base / "packages"):
        parser.error("Output must be outside the packages")
    tool = args.tool or shutil.which("cdb.exe" if WINDOWS else "strace")
    if not tool:
        parser.error("Missing cdb.exe or strace, pass --tool")
    tool = Path(tool).resolve(strict=True)
    index = json.loads((base / "packages/index.json").read_bytes())
    player, p_info = verified(base, index, "player")
    server, s_info = verified(base, index, "server")
    out.mkdir(parents=True, exist_ok=False)
    report = dict(release_id=index["release_id"], platform=platform.platform(), tool=str(tool),
                  tool_sha256=digest(tool), player=p_info, server=s_info, runs={}, passed=False)
    if WINDOWS:
        (out / "audit.cmd").write_text(COMMANDS, encoding="ascii")

    def save():
        (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    def run(name, exe, *args, code=0):
        log = (out if WINDOWS else root) / (name + ".log")
        argv = [str(exe), *map(str, args)]
        record = report["runs"][name] = dict(argv=argv, cwd=str(root))
        command = ([tool, "-sins", "-hd", "-y", ".", "-G", "-cf", out / "audit.cmd", "-logou", log]
                   if WINDOWS else [tool, "-f", "-yy", "-s", "4096", "-e", "trace=%file,mmap,connect",
                                    "-E", "LD_LIBRARY_PATH", "-o", log])
        if not WINDOWS and exe == server:
            for var in ("DISPLAY", "WAYLAND_DISPLAY", "PULSE_SERVER", "XDG_RUNTIME_DIR"):
                command.extend(["-E", var])
        record["command"] = list(map(str, command)) + argv
        print(name, flush=True)
        with subprocess.Popen(command + argv, cwd=root, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL if exe == server else subprocess.PIPE,
                              stderr=subprocess.STDOUT) as proc:
            try:
                if exe == server:
                    exercise_server(proc, exe, root, record)
                stdout, _ = proc.communicate(timeout=180)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                if not WINDOWS and log.exists():
                    log = shutil.copyfile(log, out / log.name)
        record.update(parse_events(log))
        record["code"] = proc.returncode
        if proc.returncode != code or record["errors"] or not record["files"] or not record["modules"]:
            raise RuntimeError(f"{name}: inspect {log} ({proc.returncode}, {(stdout or b'')[-250:]!r})")
        if exe == player:
            result, = [json.loads(line) for line in stdout.splitlines() if line.startswith(b"{")]
            record["result"] = result
            return result
        media = re.compile(r"^(user32|gdi32|winmm|mmdevapi|dsound|d3d\d+|dxgi|vulkan-1)\.dll$|"
                           r"^lib(SDL|X11|wayland|vulkan|GL|EGL|asound|pulse|drm)", re.I)
        record["media_modules"] = [m for m in record["modules"] if media.match(Path(m).name)]
        return record

    with tempfile.TemporaryDirectory(prefix="m20-audit-") as tmp:
        root = Path(tmp)
        try:
            start = run("save", player, "--headless", "--ticks", 120, "--save", "progress.json",
                        "--trace", "session.json", code=1)
            end = run("resume", player, "--headless", "--load", "progress.json", "--ticks", 36000)
            for name in ("progress.json", "session.json"):
                shutil.copyfile(root / name, out / name)
            server_run = run("server", server, "--root", root)
            checks = report["checks"] = {
                "saved": start["saved"] and start["policy"]["reason"] == "tick_budget" and start["tick"] == 120,
                "completed": end["loaded"] and end["policy"]["status"] == "completed",
                "opened_save": any(f.endswith("progress.json") for f in report["runs"]["resume"]["files"]),
                "authority_lock": any(f.endswith("authority.lock") for f in server_run["files"]),
                "two_worlds": server_run["ticks"] == [12, 0],
                "server_media_modules_absent": not server_run["media_modules"],
                "server_media_devices_absent": not any(re.search(r"/dev/(dri|snd)|\\Device\\(Video|Audio)", d, re.I)
                                                       for d in server_run["devices"]),
                "server_media_calls_absent": not any(WINDOWS or re.search(r"X11|wayland|pulse|pipewire", s, re.I)
                                                    for s in server_run["calls"]),
            }
            for backend in dict.fromkeys(args.backend or ([""] if args.window else [])):
                name = backend or "window"
                capture = root / (name + ".bmp")
                flags = ["--backend", backend, "--capture", capture] if backend else []
                replay = run(name, player, "--replay", "session.json", *flags)
                window = report["runs"][name]
                checks[name + "_replay"] = (replay["replayed"] and replay["tick"] == 120
                                              and replay["digest"] == start["digest"])
                checks[name + "_opened_replay"] = any(f.endswith("session.json") for f in window["files"])
                checks[name + "_window"] = (any(s.startswith("ShowWindow ") for s in window["calls"]) if WINDOWS
                                              else any(re.search(r"(X11|wayland).* = 0$", s) for s in window["calls"]))
                if backend:
                    renderer = replay["renderer"]
                    checks[name + "_device"] = (renderer["requested"] == renderer["backend"] == backend
                                                  and renderer["frames"] > 0 and bool(renderer["device"])
                                                  and not renderer["fallbacks"])
                    checks[name + "_capture"] = digest(capture) == renderer["capture"]["sha256"]
                    shutil.copyfile(capture, out / capture.name)
                    ext = "dxil" if backend == "d3d12" else "spv"
                    checks[name + "_shaders"] = all(
                        f"shaders/{stage}.{ext}" in p_info["shaders"] and
                        any(f.replace(chr(92), "/").endswith(f"/shaders/{stage}.{ext}") for f in window["files"])
                        for stage in ("vs", "ps"))
            checks["no_creator_runtime"] = not any(
                re.match(r"(?:lib)?(?:python|blender)", Path(module).name, re.I)
                for run_record in report["runs"].values() for module in run_record["modules"])
            report["passed"] = all(checks.values())
            print(checks)
        finally:
            save()
    return int(not report["passed"])


if __name__ == "__main__":
    raise SystemExit(main())
