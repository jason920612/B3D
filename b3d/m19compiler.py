"""建置隔離碰撞實驗或記憶體核心測試，沿用專案工具鏈探索。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from . import B3DError
from .m19state import digest, file_digest


def compile_benchmark(folder, tree, deadline, quota, modules=None):
    from .m19source import hashes, storage
    folder.mkdir()
    for name, data in tree.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    log = folder/"build.log"
    modules = modules or ["trial"]
    memory = modules == ["memory"]
    exe = folder / ("memory_test.exe" if memory else "M19-Benchmark.exe")
    # Use only the project-owned environment discovery script. No user input enters the command.
    setup = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "$ErrorActionPreference='Stop'; & .\\scripts\\build_m6.ps1 -EnvironmentOnly; "
             "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
             "[Environment]::GetEnvironmentVariables() | ConvertTo-Json -Compress"]
    try:
        if os.getenv("VSCMD_ARG_TGT_ARCH") == "x64" and shutil.which("cl.exe"):
            env = dict(os.environ)
        else:
            p = subprocess.run(setup, cwd=folder, timeout=max(.01, deadline-time.monotonic()),
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            log.write_bytes(p.stderr)
            if p.returncode:
                raise B3DError("CAPABILITY_UNAVAILABLE", "找不到 MSVC x64 工具。", {"log": str(log)})
            env = {k.upper(): v for k, v in json.loads(p.stdout).items()}
        tools = {}
        for tool in ["cl.exe", "link.exe"]:
            path = shutil.which(tool, path=env["PATH"])
            if not path:
                raise B3DError("CAPABILITY_UNAVAILABLE", "缺少編譯工具。", {"name": tool})
            tools[tool] = {"path": path, "sha256": file_digest(path)}
        inputs = (["/Igame/src", "game/src/memory.cpp", "game/tests/memory_test.cpp"]
                  if memory else ["game/trial/benchmark.cpp"])
        args = [tools["cl.exe"]["path"], "/std:c++latest", "/O2", "/MT", "/EHsc", "/utf-8",
                "/fp:strict", "/permissive-", "/Brepro", *inputs,
                "/Fe:" + exe.name, "/link", "psapi.lib", "/Brepro"]
        with log.open("ab") as stream:
            p = subprocess.run(args, env=env, cwd=folder, timeout=max(.01, deadline-time.monotonic()),
                               stdout=stream, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
        if p.returncode or not exe.is_file():
            raise B3DError("EXECUTION_FAILED", "MSVC 實驗建置失敗。", {"log": str(log)})
    except subprocess.TimeoutExpired as e:
        raise B3DError("RESOURCE_EXHAUSTED", "超出建置時間上限。", {"log": str(log)}) from e
    if storage(folder) > quota:
        raise B3DError("RESOURCE_EXHAUSTED", "超出儲存上限。")
    files = hashes(tree)
    artifacts = {str(p): file_digest(p) for p in (exe, log)}
    return dict(executable=str(exe), sha256=artifacts[str(exe)], artifacts=artifacts,
                source_root=str(folder), source_files=files, log=str(log), command=args,
                source_digest=digest({"modules": modules, "files": files}), modules=modules,
                toolchain=tools, toolchain_digest=digest(tools),
                dependencies={"VCToolsVersion": env.get("VCTOOLSVERSION"), "WindowsSDKVersion": env.get("WINDOWSSDKVERSION")})
