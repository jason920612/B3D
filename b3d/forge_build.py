"""M4 建置入口。來源、可寫編譯快取、候選產物和穩定版本分離。"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from . import B3DError

_HOST = Path(__file__).resolve().parents[1] / ".runtime" / "m4"
_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_MIB = 1024 ** 2


def _digest(path):
    with path.open("rb") as stream:
        return "sha256:" + hashlib.file_digest(stream, "sha256").hexdigest()


def _write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, default=str), encoding="utf8")


def freeze(root: Path, request: dict) -> dict:
    """在送入背景佇列前固定來源。工作者不能再依名稱尋找最新分支。"""
    from . import forge_source
    params = request.get("parameters", {})
    profile = params.get("profile", "release")
    if profile not in ("extension", "release"):
        raise B3DError("INVALID_ARGUMENT", "profile 必須為 release 或 extension。")
    jobs = params.get("jobs", 1)
    if type(jobs) is not int or not 1 <= jobs <= (os.cpu_count() or 1):
        raise B3DError("INVALID_ARGUMENT", "並行數必須為正整數且不超過主機處理器數。")
    name = params.get("name") or params.get("engine")
    if not isinstance(name, str) or not name:
        raise B3DError("INVALID_ARGUMENT", "缺少引擎工作樹名稱。")
    snap = forge_source.snapshot(root, name, params.get("base"))
    return dict(request, _snapshot=snap)


@contextmanager
def _lock(directory):
    marker = directory / ".building"
    try:
        handle = marker.open("x", encoding="ascii")
    except FileExistsError:
        raise B3DError("RESOURCE_EXHAUSTED", "編譯快取正在使用，請等建置完成後重試。",
                       {"lock": str(marker)}, retryable=True) from None
    try:
        with handle:
            handle.write(str(os.getpid()))
        yield
    finally:
        marker.unlink(missing_ok=True)


def _cfg(root, snap):
    """本機基準與 CLI 共用相同的 CMakeCache。其他原始碼樹採獨立快取。"""
    origin = Path(snap["origin"]).resolve()
    config = _HOST / "config.json"
    cfg = json.loads(config.read_bytes()) if config.is_file() else {}
    if cfg and origin == Path(cfg["source"]).resolve():
        parent = _HOST.resolve()
        for key in ("worktree", "cache", "install"):
            folder = Path(cfg[key]).resolve()
            if folder.parent != parent or folder == origin:
                raise B3DError("INVALID_ARGUMENT", "快取目錄必須與原始碼分開。", {"field": key})
        if len({Path(cfg[key]).resolve() for key in ("worktree", "cache", "install")}) != 3:
            raise B3DError("INVALID_ARGUMENT", "工作樹、快取、安裝目錄不可相同。")
        return parent, cfg
    key = hashlib.sha256(str(origin).encode()).hexdigest()[:20]
    parent = root / ".b3d" / "forge" / "cache" / key
    parent.mkdir(parents=True, exist_ok=True)
    libdir = os.getenv("B3D_LIBDIR") or cfg.get("libdir")
    vcvars = os.getenv("B3D_VCVARS") or cfg.get("vcvars")
    if os.name == "nt" and not vcvars:
        vswhere = Path(os.getenv("ProgramFiles(x86)", "")) / "Microsoft Visual Studio/Installer/vswhere.exe"
        if vswhere.is_file():
            result = subprocess.run([vswhere, "-latest", "-products", "*", "-requires",
                                     "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                                     "-property", "installationPath", "-utf8"], timeout=20,
                                    capture_output=True, creationflags=_HIDDEN)
            location = result.stdout.decode("utf-8-sig").strip()
            if location:
                vcvars = str(Path(location) / "VC/Auxiliary/Build/vcvars64.bat")
    return parent, {
        "worktree": (parent / "src").as_posix(), "cache": (parent / "build").as_posix(),
        "install": (parent / "install").as_posix(), "source": origin.as_posix(),
        "libdir": libdir, "vcvars": vcvars,
        "jobs": min(8, os.cpu_count() or 1),
        "args": ["-DWITH_INSTALL_PORTABLE=ON", "-DCMAKE_POLICY_VERSION_MINIMUM=3.5"] +
                (["-DLIBDIR=" + Path(libdir).as_posix()] if libdir else []),
    }


def _version(exe):
    if not exe:
        return None
    result = subprocess.run([exe, "--version"], check=True, capture_output=True,
                            timeout=15, creationflags=_HIDDEN)
    return result.stdout.decode("utf8", "replace").splitlines()[0]


def _preflight(parent, cfg, snapshot, directory, params):
    missing = []
    source = Path(snapshot["path"])
    for part in ("CMakeLists.txt", "source/blender/blenkernel/BKE_blender_version.h"):
        if not (source / part).is_file():
            missing.append(part)
    tools = {}
    for tool in ("cmake", "ninja"):
        exe = shutil.which(tool)
        if not exe:
            missing.append(tool)
        tools[tool] = {"path": exe, "version": _version(exe)}
    if os.name == "nt" and not Path(cfg.get("vcvars") or "").is_file():
        missing.append("vcvars64.bat")
    lib = cfg.get("libdir")
    if os.name == "nt" and not (lib and Path(lib).is_dir()):
        missing.append("windows_x64")
    if lib and (Path(lib) / "python").is_dir():
        if not any((Path(lib) / "python").glob("*/include/Python.h")):
            missing.append("python/*/include/Python.h")
    lock = parent / "blender-4.5.18-source.json"
    if lock.is_file():
        tools["upstream"] = json.loads(lock.read_bytes())
    inputs = [str(arg).split("=", 1)[-1] for arg in cfg["args"]]
    tools["cmake_files"] = {p: _digest(Path(p)) for p in inputs if p.endswith(".cmake") and
                            Path(p).is_file() and not Path(p).is_relative_to(Path(cfg["worktree"]))}
    if lib and (Path(lib) / ".git").exists() and shutil.which("git"):
        revision = subprocess.run(["git", "-C", lib, "rev-parse", "HEAD"], capture_output=True,
                                  timeout=15, creationflags=_HIDDEN)
        if not revision.returncode:
            tools["lib_revision"] = revision.stdout.decode().strip()
    # 單位 MiB。已建置快取仍需保留足夠空間供增量及獨立候選。
    warm = (Path(cfg["cache"]) / "CMakeCache.txt").is_file()
    same_volume = directory.stat().st_dev == parent.stat().st_dev
    free = shutil.disk_usage(parent).free // _MIB
    output_free = shutil.disk_usage(directory).free // _MIB
    required = (4096 if warm else 24576) + (2048 if same_volume else 0)
    budget = dict(jobs=params.get("jobs", min(cfg["jobs"], os.cpu_count() or 1)),
                  cache_free_mib=free, cache_required_mib=required,
                  output_free_mib=output_free, output_required_mib=2048)
    space = free >= required and output_free >= 2048
    busy = (parent / ".building").exists()
    return dict(available=not missing and space and not busy, missing=missing,
                busy=busy, enough_disk=space, budget=budget, tools=tools, warm=warm,
                config=cfg, platform=platform.platform())


def _sync(source, target, directory):
    """只更新變動檔案，保留未變更的 mtime 供 Ninja 使用。過期檔移至本次紀錄。"""
    if not source.is_dir() or target.resolve().is_relative_to(source.resolve()) or source.resolve().is_relative_to(target.resolve()):
        raise B3DError("INVALID_ARGUMENT", "來源與可寫編譯樹不可重疊。")
    target.mkdir(parents=True, exist_ok=True)
    files = {}
    def inaccessible(exc):
        raise exc
    for base in (source, target):
        for folder, dirs, names in os.walk(base, onerror=inaccessible):
            for item in dirs + names:
                path = Path(folder) / item
                props = path.lstat()
                if (stat.S_ISLNK(props.st_mode)
                        or getattr(props, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                        or (stat.S_ISREG(props.st_mode) and props.st_nlink > 1)):
                    raise B3DError("INVALID_ARGUMENT", "編譯工作樹不支援檔案連結。", {"path": str(path)})
            for name in names:
                path = Path(folder) / name
                files.setdefault(path.relative_to(base), set()).add(base)
    changed = 0
    for rel, roots in files.items():
        src, dest = source / rel, target / rel
        if source not in roots:
            saved = directory / "superseded" / rel
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(dest, saved)
        elif target not in roots or src.stat().st_size != dest.stat().st_size or _digest(src) != _digest(dest):
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        else:
            continue
        changed += 1
    return changed


def _environment(directory, cfg):
    keep = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC",
            "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432", "PROGRAMDATA",
            "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "OS", "PUBLIC"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keep}
    temp = directory / "tmp"
    temp.mkdir()
    for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR"):
        env[key] = str(temp)
    env.update(VSLANG="1033", PYTHONUTF8="1")
    if os.name == "nt":
        env.setdefault("OS", "Windows_NT")
        env["B3D_VCVARS"] = str(Path(cfg["vcvars"]).resolve())
        # 只執行本機已配置的工具鏈初始化。編譯參數透過 argv 傳給 CMake。
        result = subprocess.run('cmd.exe /d /u /c call "%B3D_VCVARS%" >nul && set',
                                executable=env["COMSPEC"],
                                capture_output=True, cwd=directory, env=env,
                                creationflags=_HIDDEN, timeout=90)
        if result.returncode:
            raise B3DError("BUILD_FAILED", "Visual Studio 工具鏈初始化失敗。",
                           {"diagnostics": result.stderr.decode("utf-16le", "replace")[-2000:]})
        for line in result.stdout.decode("utf-16le").splitlines():
            k, _, v = line.partition("=")
            if k:
                env[k.upper()] = v
    return env


def _run(command, cwd, env, log, stage):
    with log.open("ab") as output:
        output.write((f"\n[{stage}] {json.dumps(command, ensure_ascii=False)}\n").encode())
        output.flush()
        result = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=output, stderr=subprocess.STDOUT, creationflags=_HIDDEN)
    if result.returncode:
        with log.open("rb") as stream:
            stream.seek(max(0, log.stat().st_size - 32768))
            tail = stream.read().decode("utf8", "replace")
        errors = [line for line in tail.splitlines() if "error" in line.lower()]
        raise B3DError("BUILD_FAILED", f"{stage} 失敗，請查看建置日誌。",
                       {"stage": stage, "exit_code": result.returncode,
                        "diagnostics": ("\n".join(errors) or tail)[-3500:]})


def _release(root, snap, directory, params, log, manifest, request):
    from .forge_jobs import is_cancelled
    parent, cfg = _cfg(root, snap)
    check = _preflight(parent, cfg, snap, directory, params)
    manifest["preflight"] = check
    if params.get("preflight"):
        return check
    if not check["available"]:
        raise B3DError("CAPABILITY_UNAVAILABLE" if check["missing"] else "RESOURCE_EXHAUSTED",
                       "Blender 本體建置尚未就緒。", check, retryable=check["busy"])
    with _lock(parent):
        env = _environment(directory, cfg)
        manifest["msvc"] = env.get("VCTOOLSVERSION")
        manifest["sdk"] = env.get("WINDOWSSDKVERSION")
        manifest["files_updated"] = _sync(Path(snap["path"]), Path(cfg["worktree"]), directory)
        cmake = check["tools"]["cmake"]["path"]
        commands = [
            [cmake, "-S", cfg["worktree"], "-B", cfg["cache"], "-G", "Ninja",
             "-DCMAKE_BUILD_TYPE=Release", "-DCMAKE_INSTALL_PREFIX=" + cfg["install"], *cfg["args"]],
            [cmake, "--build", cfg["cache"], "--target", "install", "--parallel", str(check["budget"]["jobs"])],
        ]
        manifest["commands"] = commands
        _write(directory / "manifest.json", manifest)
        for command, stage in zip(commands, ("configure", "compile-install")):
            if is_cancelled(root, request):
                raise B3DError("CANCELLED", "建置已在階段切換前取消。", {"stage": stage})
            _run(command, parent, env, log, stage)
        # 僅攜入 CMake 本次明列的檔案，排除舊版安裝目錄殘留。
        install = Path(cfg["install"]).resolve()
        runtime = directory / "runtime"
        listing = Path(cfg["cache"]) / "install_manifest.txt"
        if not listing.is_file():
            raise B3DError("BUILD_FAILED", "找不到 CMake 安裝清單。")
        runtime_files = []
        for item in listing.read_text(encoding="utf8").splitlines():
            if not item:
                continue
            path = Path(item).resolve()
            if not path.is_relative_to(install) or not path.is_file():
                raise B3DError("BUILD_FAILED", "安裝清單含缺件或越界的檔案。", {"path": item})
            dest = runtime / path.relative_to(install)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
            if dest.suffix.lower() in (".dll", ".pyd", ".so", ".dylib") or (
                    dest.suffix == ".py" and "startup" in dest.parts):
                runtime_files.append(str(dest))
        exe = runtime / ("blender.exe" if os.name == "nt" else "blender")
        if not exe.is_file():
            raise B3DError("BUILD_FAILED", "本體編譯未產生 Blender 執行檔。")
        node = Path(snap["path"]) / "source/blender/nodes/geometry/nodes/node_geo_mesh_primitive_grid.cc"
        suite = "city-node" if node.exists() and b"GeometryNodeB3DRoad" in node.read_bytes() else "smoke"
        return {"path": str(exe), "install_manifest_digest": _digest(listing),
                "required_suite": suite, "files": sorted(set(runtime_files)),
                "configuration": cfg["args"], "files_updated": manifest["files_updated"]}


def dispatch(root: Path, request: dict) -> dict:
    from . import forge_source
    from .forge_channel import register
    from .forge_jobs import before_publish
    root = root.resolve()
    params = request["parameters"]
    profile = params.get("profile", "release")
    if "_snapshot" not in request:
        request = freeze(root, request)
    snap = request["_snapshot"]
    directory = root / ".b3d" / "forge" / "builds" / uuid4().hex
    directory.mkdir(parents=True)
    log = directory / "build.log"
    manifest_path = directory / "manifest.json"
    common = dict(source_digest=snap["source_digest"], profile=profile, log=str(log),
                  manifest=str(manifest_path), engine=snap["name"])
    manifest = dict(common, source=snap, started_at=time.time(), task_id=request.get("task_id"))
    log.touch()
    _write(manifest_path, manifest)
    try:
        forge_source.verify(snap)
        if profile == "extension":
            from .forge_extension import build
            info = build(root, snap, directory, params)
        elif profile == "release":
            info = _release(root, snap, directory, params, log, manifest, request)
        else:
            raise B3DError("INVALID_ARGUMENT", "未知建置設定。")
        info = {**common, **info}
        manifest["result"] = dict(info)
        if params.get("preflight"):
            manifest["status"] = "preflight"
            return info
        forge_source.verify(snap)
        manifest["executable_digest"] = _digest(Path(info["path"]))
        before_publish(root, request)
        candidate = register(root, info)
        manifest.update(status="succeeded", build_id=candidate["build_id"])
        return {**info, **candidate, "manifest": str(manifest_path), "log": info["log"]}
    except (B3DError, OSError, ValueError, subprocess.SubprocessError) as exc:
        if not isinstance(exc, B3DError):
            exc = B3DError("BUILD_FAILED", f"建置失敗，{exc}")
        exc.details = {**common, **exc.details}
        manifest.update(status="failed", error={"code": exc.code, "message": str(exc), "details": exc.details})
        with log.open("a", encoding="utf8") as stream:
            stream.write(f"\n{exc.code}: {exc}\n")
        raise exc
    finally:
        manifest["completed_at"] = time.time()
        _write(manifest_path, manifest)
