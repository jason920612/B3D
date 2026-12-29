"""Linux x86-64 原生研究建置。信任摘要與整批配額由 m19source 核對。"""
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import time

from .m19source import DEFAULT, EXPIRED, SCORER, build_jobs, check, hashes, native_modules, scorer_artifacts, storage
from .m19state import digest, file_digest

LOADER = "/lib64/ld-linux-x86-64.so.2"
NARROW = (["trial"], ["memory"])
UNAVAILABLE = "CAPABILITY_UNAVAILABLE"
FAILED = "EXECUTION_FAILED"


def preflight(modules):
    check(sys.platform == "linux" and platform.machine() in ("x86_64", "amd64")
          and os.access(LOADER, os.X_OK) and Path("/proc/self/stat").is_file(),
          "需要 Linux x86-64、glibc 與 procfs。", UNAVAILABLE)
    check(isinstance(modules, list) and modules and all(
        isinstance(m, str) and re.fullmatch("[a-z][a-z0-9_]*", m) for m in modules), "無效的模組名稱。")
    names = ["clang++", "ld"]
    if modules not in NARROW:
        names += ["cmake", "ninja", "ar", "ranlib"]
    tools = {"loader": LOADER}
    for name in names:
        path = shutil.which(name, path=os.defpath)
        check(path and os.path.isabs(path), "找不到 Linux 原生編譯工具。", UNAVAILABLE, tool=name)
        tools[name] = path
    return tools


def _commands(tools, modules):
    cxx = tools["clang++"]
    if modules in NARROW:
        memory = modules == ["memory"]
        sources = ["game/src/memory.cpp", "game/tests/memory_test.cpp"] if memory else ["game/trial/benchmark.cpp"]
        name = "memory_test" if memory else "M19-Benchmark"
        flags = ["-std=c++23", "-O2", "-fno-fast-math", "-ffp-contract=off", "-pthread", "-Igame/src"]
        objects = ["out/" + Path(src).stem + ".o" for src in sources]
        commands = [[cxx, *flags, "-MD", "-c", src, "-o", obj] for src, obj in zip(sources, objects)]
        commands.append([cxx, "-pthread", *objects, "-o", "out/" + name])
        return name, {}, commands
    probes = {"memory_test": "memory_test", "memory_probe": "m19_memory_probe"} if modules == DEFAULT else {}
    configure = [tools["cmake"], "-S", "game/linux", "-B", "out", "-G", "Ninja",
                 "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_CXX_COMPILER=" + cxx,
                 "-DCMAKE_MAKE_PROGRAM=" + tools["ninja"], "-DBUILD_TESTING=" + ("ON" if probes else "OFF")]
    if modules != ["core"]:
        configure += ["-DB3D_MODULES=ON", "-DB3D_MODULE_LIST=" + ",".join(native_modules(modules))]
    if modules == SCORER:
        configure.append("-DB3D_NPC_CLEARANCE=ON")
    if "play" in modules:
        configure.append("-DB3D_RESEARCH_HOST_ONLY=ON")
    if "network" in modules:
        probes.update(network_server="b3d-server", network_client="b3d-client")
    build = [tools["cmake"], "--build", "out", "--parallel", build_jobs(), "--target", "b3d-game", *probes.values()]
    return "b3d-game", probes, [configure, build]


def _stop_session(proc):
    # Ninja 為個別編譯工作各開程序群組，單殺 CMake 的群組會留下編譯器。
    # 先終止父群組，再收取同一工作階段中其餘群組，直到沒有新群組。
    # 保留 leader 的 wait 到最後，避免工作階段編號被重用。
    groups, killed = {proc.pid}, set()
    while groups:
        killed.update(groups)
        for group in groups:
            try:
                os.killpg(group, signal.SIGKILL)
            except ProcessLookupError:
                pass
        pending = set()
        for entry in os.scandir("/proc"):
            if entry.name.isdecimal():
                pid = int(entry.name)
                try:
                    if os.getsid(pid) == proc.pid:
                        pending.add(os.getpgid(pid))
                except ProcessLookupError:
                    pass
        groups = pending - killed
    proc.wait()


def _run(args, folder, limit, output):
    limit()
    # 不繼承呼叫端的編譯旗標、預載函式庫、CMake 工具鏈或候選授權。
    env = dict(PATH=os.defpath, LC_ALL="C", HOME=str(folder), TMPDIR=str(folder / "out"))
    with output.open("ab") as stream:
        proc = subprocess.Popen(args, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=stream,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while proc.poll() is None:
                try:
                    proc.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    limit()
        finally:
            if proc.returncode is None:
                _stop_session(proc)
    limit()
    if proc.returncode:
        with output.open("rb") as stream:
            stream.seek(max(0, output.stat().st_size - 4096))
            tail = stream.read(4096).decode("utf8", "replace")
        check(False, "隔離編譯或相依檢查失敗。", FAILED, exit_code=proc.returncode,
              log=str(output), diagnostic=tail)


def _dependencies(folder, tools, modules, programs, limit):
    out = folder / "out"
    if modules in NARROW:
        deps = [line for p in out.glob("*.d") for line in p.read_text().split()]
    else:
        report = out / "headers.log"
        _run([tools["ninja"], "-C", "out", "-t", "deps"], folder, limit, report)
        deps = [line.strip() for line in report.read_text().splitlines() if line.startswith("    ")]
    # 工作樹中的檔案由 source_files 追蹤。系統標頭和動態連結庫則按絕對路徑追蹤。
    paths = {p for p in set(deps) if p.startswith("/") and not Path(p).is_relative_to(folder)}
    check(paths, "找不到編譯標頭紀錄。", FAILED)
    report = out / "libraries.log"
    for program in programs:
        _run([LOADER, "--list", str(program)], folder, limit, report)
    paths.update(re.findall(r"(?:=> |^\s*)(/[^\n]+?) \(0x", report.read_text(), re.M))
    return {p: file_digest(p) for p in sorted(paths)}


def compile_tree(folder, tree, modules, deadline, quota):
    tools = preflight(modules)
    target, probes, commands = _commands(tools, modules)
    log = folder / "build.log"
    out = folder / "out"

    def limit():
        check(time.monotonic() <= deadline and storage(folder) <= quota, "研究建置達到預算上限。",
              "RESOURCE_EXHAUSTED", log=str(log))

    check(sum(map(len, tree.values())) <= quota, "來源超過建置預算。", "RESOURCE_EXHAUSTED")
    folder.mkdir(mode=0o700)
    out.mkdir()
    limit()
    for name, data in tree.items():
        path = folder / name
        check(path.resolve() == path and path.is_relative_to(folder), "工作樹路徑不合法。", "PERMISSION_DENIED")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    binaries = {name: dict(path=p, sha256=file_digest(p)) for name, p in tools.items()}
    for args in commands:
        _run(args, folder, limit, log)
    exe = out / target
    extra = {key: str(out / name) for key, name in probes.items()}
    programs = [exe, *(out / name for name in probes.values())]
    if modules not in NARROW:
        programs.extend(out / f"b3d_counter_{variant}.so" for variant in ("v1", "v2", "bad"))
    check(all(p.is_file() and p.resolve() == p and os.access(p, os.X_OK) for p in programs),
          "缺少可執行的原生產物。", FAILED, log=str(log))
    external = _dependencies(folder, tools, modules, programs, limit)
    files = hashes(tree)
    check(all(file_digest(folder / k) == v for k, v in files.items()), "工作樹已改變。", EXPIRED)
    check(all(file_digest(t["path"]) == t["sha256"] for t in binaries.values()), "工具鏈已改變。", EXPIRED)
    toolchain = dict(platform="linux-x86_64", binaries=binaries, settings=commands)
    artifacts = {str(p): file_digest(p) for p in [*programs, log]}
    artifacts.update({t["path"]: t["sha256"] for t in binaries.values()})
    artifacts.update(external)
    deps = {k: v for k, v in files.items() if k.startswith(("game/vendor/", "game/play/graph/lua/"))}
    deps["linux_system_files"] = digest(external)
    extra.update(scorer_artifacts(out, tree, modules, artifacts))
    limit()
    return dict(executable=str(exe), sha256=artifacts[str(exe)], artifacts=artifacts, **extra,
                source_root=str(folder), source_files=files, log=str(log), command=commands,
                source_digest=digest({"modules": modules, "files": files}), modules=modules,
                toolchain=toolchain, toolchain_digest=digest(toolchain), dependencies=deps)
