"""本機 Blender 背景適配器。每次預覽均重新開啟已保存的原生檔。"""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar

from . import B3DError


_SCRIPT = Path(__file__).resolve().with_name("blender_scene.py")
_ASSETS = _SCRIPT.with_name("blender_assets.py")
_RUNTIME = _SCRIPT.parents[1] / ".runtime" / "blender"
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_ANGLES = ("perspective", "front", "top")
_SCOPE = ContextVar("b3d_workspace", default=None)


@contextmanager
def workspace(root: Path, channel: str | None = None):
    """程序內可重入，不更動 os.environ 或其他執行緒。"""
    root = Path(root).resolve()
    outer = _SCOPE.get()
    default = outer[1] if outer and outer[0] == root else os.getenv("B3D_CHANNEL", "stable")
    token = _SCOPE.set((root, channel or default))
    try:
        yield
    finally:
        _SCOPE.reset(token)


def verify(info):
    try:
        if ("sha256:" + _digest(Path(info["path"])) != info.get("binary_id", info["build_id"])
                or any("sha256:" + _digest(Path(p)) != digest
                       for p, digest in info.get("file_hashes", {}).items())):
            raise B3DError("REVISION_CONFLICT", "已登錄的引擎或擴充檔案已變更。")
    except OSError as exc:
        raise B3DError("CAPABILITY_UNAVAILABLE", "已登錄引擎檔案無法讀取。") from exc


def bootstrap(info):
    path = info.get("bootstrap")
    if path and Path(path).parent.name != "startup":
        return ["--python", path]
    return []


def installations():
    """只列出已知位置，不遞迴掃描磁碟或啟動安裝程式。"""
    override = os.environ.get("B3D_BLENDER")
    if override:
        yield "environment", Path(override).expanduser().resolve()
    exe = "blender.exe" if os.name == "nt" else "blender"
    yield "bundled", _RUNTIME / exe
    found = shutil.which(exe)
    if found:
        yield "path", Path(found).resolve()
    if os.name == "nt":
        for var, default in (("ProgramFiles", r"C:\Program Files"), ("LOCALAPPDATA", None)):
            folder = os.environ.get(var, default)
            if folder:
                base = Path(folder) / ("Programs" if var == "LOCALAPPDATA" else "") / "Blender Foundation"
                for item in sorted(base.glob("Blender */blender.exe"), reverse=True):
                    yield "installed", item.resolve()
    elif sys.platform == "darwin":
        yield "installed", Path("/Applications/Blender.app/Contents/MacOS/Blender")


def _locate() -> Path | None:
    # 使用者明確指定的路徑失效時不可悄悄改用其他版本。
    return next((p.resolve() for origin, p in installations()
                 if origin == "environment" or p.is_file()), None)


def _digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def probe() -> dict:
    scope = _SCOPE.get()
    if scope and (scope[0] / ".b3d" / "workspace.sqlite3").is_file():
        from . import forge_channel
        if scope[1] != "official":
            forge_channel._channel(scope[1])
        return forge_channel.resolve(*scope)
    return probe_path()


def probe_path(path=None) -> dict:
    info = {"engine_id": "official", "mode": "headless", "available": False, "path": None}
    try:
        exe = Path(path) if path is not None else _locate()
        info["path"] = str(exe) if exe else None
        info["origin"] = next((label for label, p in installations() if p == exe), "external")
        if not exe or not exe.is_file():
            return dict(info, reason="找不到 Blender，請將 B3D_BLENDER 設為執行檔完整路徑。")
        result = subprocess.run(
            [exe, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=15, creationflags=_FLAGS,
        )
        text = result.stdout.decode("utf-8", "replace")
        match = re.search(r"^Blender (\d+)\.(\d+)\.(\d+)", text, re.MULTILINE)
        if result.returncode or not match:
            return dict(info, reason="指定程式未成功回報 Blender 版本。")
        info["version"] = ".".join(match.groups())
        if tuple(map(int, match.groups()[:2])) < (4, 5):
            return dict(info, reason="M1 城市適配器需要 Blender 4.5 或以上版本。")
        if not _SCRIPT.is_file():
            return dict(info, reason="缺少城市適配器 blender_scene.py。")
        info.update(available=True, build_id="sha256:" + _digest(exe),
                    adapter_id="city:" + _digest(_SCRIPT))
        if _ASSETS.is_file():
            info["asset_adapter_id"] = "assets:" + _digest(_ASSETS)
        return info
    except (OSError, subprocess.TimeoutExpired) as exc:
        return dict(info, reason=f"無法探測 Blender，{exc}")


def _require(expected: dict | None = None) -> dict:
    scope = _SCOPE.get()
    if scope and expected and expected.get("build_id"):
        from . import forge_channel
        info = forge_channel.resolve(scope[0], expected["build_id"])
    else:
        info = probe()
    if not info["available"]:
        raise B3DError("CAPABILITY_UNAVAILABLE", info["reason"], info)
    for key in ("build_id", "adapter_id"):
        if expected and expected.get(key) and expected[key] != info[key]:
            raise B3DError("REVISION_CONFLICT", "Blender 或適配器版本已變更，請重新規劃。",
                           {"field": key, "expected": expected[key], "actual": info[key]})
    return info


def _threads():
    limit = min(8, os.cpu_count() or 1)
    try:
        return max(1, min(limit, int(os.getenv("B3D_WORKER_THREADS", limit))))
    except ValueError:
        return limit


def _run(info: dict, directory: Path, command: list, *, blend=None, cancel=None):
    # 每個工作程序分離使用者設定、暫存與標準輸出。不要使 Blender 日誌混進 CLI JSON。
    args = [info["path"], "--background", "--factory-startup", "--disable-autoexec",
            "--python-exit-code", "1", *bootstrap(info)]
    if blend is not None:
        args.append(blend)
    with tempfile.TemporaryDirectory(dir=directory) as scratch, tempfile.TemporaryFile() as log:
        # 重新載入前也應核對建置，避免同一份成果混用兩版引擎或適配器。
        script = Path(scratch) / _SCRIPT.name
        shutil.copyfile(_SCRIPT, script)
        verify(info)
        if "city:" + _digest(script) != info["adapter_id"]:
            raise B3DError("REVISION_CONFLICT", "工作期間 Blender 或適配器已更換。")
        if command[0] in ("assets", "build_with_assets", "build_with_tools_assets"):
            script = Path(scratch) / _ASSETS.name
            shutil.copyfile(_ASSETS, script)
            if "assets:" + _digest(script) != info.get("asset_adapter_id"):
                raise B3DError("REVISION_CONFLICT", "工作期間材質適配器已更換。")
        if command[0] in ("build_with_tools", "build_with_tools_assets"):
            from . import world_tool
            script = Path(scratch) / world_tool.SCRIPT.name
            shutil.copyfile(world_tool.SCRIPT, script)
            if "world-tools:" + _digest(script) != info.get("world_tool_adapter_id"):
                raise B3DError("REVISION_CONFLICT", "工作期間工具裝配器已更換。")
        args.extend(["--threads", str(_threads()), "--python", script, "--", *command])
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("BLENDER_", "PYTHON"))}
        env.update(BLENDER_USER_RESOURCES=scratch, TMP=scratch, TEMP=scratch, TMPDIR=scratch)
        deadline = time.monotonic() + 900
        with subprocess.Popen(args, cwd=scratch, env=env, creationflags=_FLAGS,
                              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT) as child:
            try:
                while child.poll() is None:
                    if cancel is not None and cancel.exists():
                        raise B3DError("CANCELLED", "已取消 Blender 工作。")
                    if time.monotonic() >= deadline:
                        raise B3DError("WAIT_TIMEOUT", "Blender 工作逾時。",
                                       {"step": command[0]}, retryable=True)
                    try:
                        child.wait(timeout=0.25)
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait()
        if child.returncode:
            log.seek(max(0, log.tell() - 4096))
            raise B3DError("EXECUTION_FAILED", "Blender 執行失敗。",
                           {"step": command[0], "returncode": child.returncode,
                            "diagnostic": log.read().decode("utf-8", "replace").strip()})
        verify(info)


def _check_output(path: Path):
    if not path.is_file() or path.stat().st_size < 32:
        raise B3DError("EXECUTION_FAILED", "Blender 未產生有效檔案。", {"path": str(path)})
    if path.suffix.lower() == ".png":
        with path.open("rb") as image:
            header = image.read(16)
            image.seek(-12, os.SEEK_END)
            if header != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" or image.read() != b"\0\0\0\0IEND\xaeB\x60\x82":
                raise B3DError("EXECUTION_FAILED", "預覽 PNG 格式不正確或內容不完整。")


def _capture(info: dict, blend: Path, output: Path, angle: str, cancel=None):
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        raise B3DError("REVISION_CONFLICT", "拒絕覆寫現有影像。", {"path": str(output)})
    with tempfile.TemporaryDirectory(dir=output.parent) as stage:
        temp = Path(stage) / "capture.png"
        _run(info, temp.parent, ["capture", temp, angle], blend=blend, cancel=cancel)
        _check_output(temp)
        temp.replace(output)


def capture(blend: Path, output: Path, angle: str, *, expected: dict | None = None) -> None:
    if angle not in _ANGLES or output.suffix.lower() != ".png":
        raise B3DError("INVALID_ARGUMENT", "請指定支援的視角及 PNG 輸出。", {"angles": _ANGLES})
    if not blend.is_file():
        raise B3DError("NOT_FOUND", "找不到原生場景。", {"path": str(blend)})
    try:
        _capture(_require(expected), blend.resolve(), output.resolve(), angle)
    except OSError as exc:
        raise B3DError("EXECUTION_FAILED", f"無法取得場景預覽，{exc}") from exc


def build(model: dict, directory: Path) -> dict:
    info = _require(model.get("engine"))
    directory = directory.resolve()
    blend = directory / "scene.blend"
    preview = directory / "preview.png"
    cancel = directory / ".cancel"
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if blend.exists() or preview.exists():
            raise B3DError("REVISION_CONFLICT", "工作目錄已有成果，請使用新目錄。")
        with tempfile.TemporaryDirectory(dir=directory) as stage:
            source = Path(stage) / "model.json"
            source.write_text(json.dumps(model, allow_nan=False, ensure_ascii=False), encoding="utf-8")
            operation = "build"
            if model.get("bindings"):
                expected = (model.get("engine") or {}).get("asset_adapter_id")
                if not info.get("asset_adapter_id"):
                    raise B3DError("CAPABILITY_UNAVAILABLE", "缺少材質適配器。")
                if expected and expected != info["asset_adapter_id"]:
                    raise B3DError("REVISION_CONFLICT", "材質適配器已更換，請重新規劃。")
                operation = "build_with_assets"
            if model.get("world_tools"):
                info = {**info, "world_tool_adapter_id": model["world_tools"][0]["adapter_id"]}
                operation = "build_with_tools_assets" if model.get("bindings") else "build_with_tools"
            _run(info, directory, [operation, source, blend], cancel=cancel)
        _check_output(blend)
        _capture(info, blend, preview, "perspective", cancel=cancel)
        return {"blend": str(blend), "preview": str(preview), "engine": info}
    except OSError as exc:
        raise B3DError("EXECUTION_FAILED", f"無法建立場景，{exc}") from exc
