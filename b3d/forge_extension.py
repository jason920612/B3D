"""Windows 原生道路擴充。只在新目錄編譯並組裝 Blender 副本。"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess

from . import B3DError, engine


def _versions(parent):
    if not parent.is_dir():
        return []
    return sorted((p for p in parent.iterdir() if p.is_dir() and
                   all(s.isdigit() for s in p.name.split("."))),
                  key=lambda p: tuple(map(int, p.name.split("."))), reverse=True)


def probe():
    """以實際檔案驗證 MSVC x64 工具鏈，不需要開啟開發者命令提示字元。"""
    if os.name != "nt":
        return dict(available=False, reason="目前 extension 支援 Windows x64。")
    pf = Path(os.environ["ProgramFiles(x86)"])
    vswhere = pf / "Microsoft Visual Studio/Installer/vswhere.exe"
    if not vswhere.is_file():
        return dict(available=False, reason="缺少 Visual Studio Installer 的 vswhere.exe。")
    try:
        vs = subprocess.run([vswhere, "-latest", "-products", "*", "-requires",
                             "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                             "-property", "installationPath", "-utf8"],
                            capture_output=True, encoding="utf-8-sig", timeout=15,
                            creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        return dict(available=False, reason=f"無法查詢 MSVC，{exc}")
    kits = Path(os.getenv("WindowsSdkDir") or pf / "Windows Kits/10")
    kit = next((k for k in _versions(kits / "Include")
                if (k / "ucrt/stdio.h").is_file() and (k / "um/windows.h").is_file()
                and (kits / "Lib" / k.name / "um/x64/kernel32.lib").is_file()
                and (kits / "Lib" / k.name / "ucrt/x64/libucrt.lib").is_file()), None)
    if not kit:
        return dict(available=False, reason="缺少 Windows SDK x64 的標頭或程式庫。")
    tools = Path(vs.stdout.strip()) / "VC/Tools/MSVC"
    for vc in _versions(tools) if vs.stdout.strip() else []:
        compiler = vc / "bin/Hostx64/x64/cl.exe"
        if compiler.is_file() and (vc / "lib/x64/libcmt.lib").is_file():
            return dict(available=True, compiler=str(compiler), version=vc.name,
                        sdk=kit.name, sdk_root=str(kits), tool_root=str(vc))
    return dict(available=False, reason="請在 Visual Studio 安裝 MSVC x64 C++ 工具。")


def _environment(info, temp):
    """不繼承編譯旗標、通道選擇、登入資料或使用者的 INCLUDE/LIB。"""
    tools, kits = Path(info["tool_root"]), Path(info["sdk_root"])
    headers, libs = kits / "Include" / info["sdk"], kits / "Lib" / info["sdk"]
    system = Path(os.environ["SystemRoot"])
    return {
        "SystemRoot": str(system), "WINDIR": str(system),
        "PATH": os.pathsep.join(map(str, [Path(info["compiler"]).parent, system / "System32"])),
        "INCLUDE": os.pathsep.join(map(str, [tools / "include", headers / "ucrt",
                                               headers / "shared", headers / "um"])),
        "LIB": os.pathsep.join(map(str, [tools / "lib/x64", libs / "ucrt/x64", libs / "um/x64"])),
        "TMP": str(temp), "TEMP": str(temp), "VSLANG": "1033",
    }


def build(root: Path, snapshot: dict, directory: Path, parameters: dict) -> dict:
    """輸入快照包含 road.cpp、b3d_road.py；上層負責註冊及驗證。"""
    source = Path(snapshot["path"]).resolve()
    output = Path(directory).resolve()
    baseline = snapshot.get("executable") or engine._locate()
    if not baseline or not Path(baseline).is_file():
        raise B3DError("CAPABILITY_UNAVAILABLE", "未找到 Blender 基準執行檔。")
    exe = Path(baseline).resolve()
    if output.is_relative_to(exe.parent) or output.is_relative_to(source):
        raise B3DError("INVALID_ARGUMENT", "擴充輸出不可位於來源或 Blender 安裝目錄。")
    for name in ("road.cpp", "b3d_road.py"):
        if not (source / name).is_file() or (source / name).resolve().parent != source:
            raise B3DError("MISSING_DEPENDENCY", f"擴充來源缺少獨立檔案 {name}。")
    info = probe()
    if not info["available"]:
        raise B3DError("CAPABILITY_UNAVAILABLE", info["reason"], info)
    base = engine.probe_path(exe)
    if not base["available"]:
        raise B3DError("CAPABILITY_UNAVAILABLE", base["reason"], base)
    if snapshot.get("binary_id") and snapshot["binary_id"] != base["build_id"]:
        raise B3DError("REVISION_CONFLICT", "分支建立後，Blender 基準執行檔已改變。")
    ver = ".".join(base["version"].split(".")[:2])
    startup = Path(ver) / "scripts/startup"
    if not (exe.parent / startup).is_dir() or not (exe.parent / ver / "python").is_dir():
        raise B3DError("CAPABILITY_UNAVAILABLE", "請使用包含 scripts/startup 的可攜 Blender 版本。")
    wanted = sum(p.stat().st_size for p in exe.parent.rglob("*") if p.is_file()) + 64 * 1024**2
    free = shutil.disk_usage(next(p for p in (output, *output.parents) if p.is_dir())).free
    info.update(profile="extension", required_bytes=wanted, free_bytes=free,
                source_digest=snapshot["source_digest"], baseline_binary=base["build_id"])
    if free < wanted:
        raise B3DError("RESOURCE_EXHAUSTED", "可用磁碟空間不足以部署獨立 Blender 副本。", info)
    if parameters.get("preflight"):
        return info

    stage = output / "compile"
    runtime = output / "runtime"
    log = output / "extension.log"
    if runtime.exists() or log.exists() or stage.exists():
        raise B3DError("REVISION_CONFLICT", "請使用全新的建置目錄，不可覆寫既有候選。")
    stage.mkdir(parents=True)
    # 在短相對路徑下建置，避免工作樹路徑含空白或非 ASCII 字元時誤解析。
    for name in ("road.cpp", "b3d_road.py"):
        shutil.copyfile(source / name, stage / name)
    command = [info["compiler"], "/nologo", "/utf-8", "/LD", "/std:c++17",
               "/EHsc", "/O2", "/MT", "road.cpp", "/link", "/OUT:b3d_road.dll", "/Brepro"]
    diagnostic = {"log": str(log), "command": command}
    with log.open("xb") as stream:
        stream.write((subprocess.list2cmdline(command) + "\n").encode())
        stream.flush()
        try:
            compile((stage / "b3d_road.py").read_bytes(), "b3d_road.py", "exec")
            proc = subprocess.run(command, cwd=stage, stdin=subprocess.DEVNULL, stdout=stream,
                                  stderr=subprocess.STDOUT, env=_environment(info, stage),
                                  timeout=180, creationflags=subprocess.CREATE_NO_WINDOW)
        except (SyntaxError, subprocess.TimeoutExpired, OSError) as exc:
            stream.write(str(exc).encode("utf-8"))
            raise B3DError("BUILD_FAILED", str(exc), diagnostic) from exc
    if proc.returncode or not (stage / "b3d_road.dll").is_file():
        diagnostic.update(exit_code=proc.returncode, tail=log.read_text("utf-8", errors="replace")[-3000:])
        raise B3DError("BUILD_FAILED", "原生道路擴充編譯失敗。", diagnostic)

    # 先成功編譯再複製。所有複製均為獨立檔案，避免硬連結寫入基準。
    ignored = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pdb", "b3d_road.dll", "b3d_road.py")

    def exclude(folder, names):
        omit = ignored(folder, names)
        if Path(folder) == exe.parent:
            omit.add("portable")
        if Path(folder) == exe.parent / ver:
            omit.add("config")
        return omit

    shutil.copytree(exe.parent, runtime, ignore=exclude)
    bootstrap = runtime / startup / "b3d_road.py"
    library = runtime / "b3d_road.dll"
    shutil.copyfile(stage / "b3d_road.py", bootstrap)
    shutil.copyfile(stage / "b3d_road.dll", library)
    if "sha256:" + engine._digest(runtime / exe.name) != base["build_id"]:
        raise B3DError("REVISION_CONFLICT", "複製期間 Blender 基準版本已改變。")
    return dict(info, **diagnostic, path=str(runtime / exe.name), bootstrap=str(bootstrap),
                files=[str(library)], native_sha256=engine._digest(library))
