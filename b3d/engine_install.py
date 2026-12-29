"""發現已安裝的引擎並將本機建置登記至工作空間。"""
import json
import os
from pathlib import Path

from . import B3DError, engine, forge_channel, store


def _path(value):
    if not isinstance(value, str) or not value.strip():
        raise B3DError("INVALID_ARGUMENT", "請指定 Blender 執行檔、安裝目錄或 manifest.json。")
    path = Path(value).expanduser().resolve()
    if path.is_dir():
        path /= "blender.exe" if os.name == "nt" else "blender"
    return path


def _discover(params):
    choices = list(engine.installations())
    if "path" in params:
        choices.append(("explicit", _path(params["path"])))
    selected = engine._locate()
    items = {}
    for label, path in choices:
        if label not in {"environment", "explicit"} and not path.is_file():
            continue
        if path not in items:
            items[path] = dict(engine.probe_path(path), origin=label, selected=path == selected)
    return {"selected": str(selected) if selected else None, "items": list(items.values())}


def _manifest(root, path):
    """只從清單旁的 runtime 取檔，舊機的絕對路徑只用來求相對名稱。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        result = data["result"]
        old = Path(result["path"]).parent
        runtime = path.parent / "runtime"
        executable = runtime / ("blender.exe" if os.name == "nt" else "blender")
        if (data["status"] != "succeeded" or not data["build_id"] or
                not executable.resolve().is_relative_to(path.parent) or
                "sha256:" + engine._digest(executable) != data["executable_digest"]):
            raise B3DError("REVISION_CONFLICT", "清單狀態或 Blender 執行檔與建置結果不符。")

        def local(original):
            target = (runtime / Path(original).relative_to(old)).resolve()
            if not target.is_relative_to(runtime):
                raise ValueError("runtime")
            return str(target)

        info = {"profile": result["profile"], "path": str(executable),
                "source_digest": result["source_digest"], "manifest": str(path),
                "required_suite": result.get("required_suite", "smoke"),
                "files": [local(p) for p in result["files"]],
                "bootstrap": local(result["bootstrap"]) if result.get("bootstrap") else None}
        return forge_channel.register(root, info, expected_id=data["build_id"])
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise B3DError("INVALID_ARGUMENT", "請提供完整的成功建置清單及同目錄的 runtime。",
                       {"path": str(path), "reason": str(exc)}) from exc


def _register(root, path):
    if path.name.lower() == "manifest.json":
        return _manifest(root, path)
    if not path.is_file() or path.name.lower() not in {"blender.exe", "blender"}:
        raise B3DError("INVALID_ARGUMENT", "找不到指定的 Blender 執行檔。", {"path": str(path)})
    if path.parent.name == "runtime" and (path.parent.parent / "manifest.json").exists():
        raise B3DError("INVALID_ARGUMENT", "B3D 候選請用原生建置 manifest.json 登錄，保留相依鎖。",
                       {"path": str(path.parent.parent / "manifest.json")})
    info = engine.probe_path(path)
    if not info["available"]:
        raise B3DError("CAPABILITY_UNAVAILABLE", info["reason"], info)
    info.update(profile="external", engine_id="external", required_suite="smoke")
    engine.verify(info)
    with forge_channel._open(root) as db, store.transaction(db):
        forge_channel._relocate(db, info)
        saved = forge_channel._save(db, info)
    engine.verify(saved)
    return saved


def _doctor(root, params):
    ref = params.get("engine", os.getenv("B3D_CHANNEL", "stable"))
    issues, actions = [], []
    data = {}
    try:
        if (root / ".b3d" / "workspace.sqlite3").is_file():
            data = forge_channel.resolve(root, ref)
        elif ref in ("official", "stable"):
            data = forge_channel._official()
        else:
            raise B3DError("NOT_FOUND", "查詢指定建置需要工作空間。")
        if not data.get("available"):
            raise B3DError("CAPABILITY_UNAVAILABLE", data.get("reason", "引擎不可用。"))
        current = engine.probe_path(data["path"])
        if not current["available"]:
            raise B3DError("CAPABILITY_UNAVAILABLE", current["reason"])
        if current["build_id"] != data.get("binary_id", data["build_id"]):
            raise B3DError("REVISION_CONFLICT", "探測期間 Blender 已變更。")
    except B3DError as exc:
        issues.append({"code": exc.code, "message": str(exc), "details": exc.details})
        actions = ["engine discover", "查核安裝路徑及原建置，恢復舊版或明確登錄並驗證新版。"]
    return {**{k: data.get(k) for k in ("path", "build_id", "version", "origin", "profile")},
            "engine": ref, "available": not issues, "issues": issues, "actions": actions}


def dispatch(root, request):
    op, params = request["operation"], request.get("parameters", {})
    root = Path(root).resolve()
    if op == "engine.discover":
        return _discover(params)
    if op == "engine.doctor":
        return _doctor(root, params)
    if op == "engine.register":
        info = _register(root, _path(params.get("path")))
        with forge_channel._open(root) as db:
            validation = forge_channel._validation(db, info)
        keys = ("build_id", "version", "path", "profile", "origin", "required_suite")
        return {**{k: info.get(k) for k in keys}, "validation": validation}
    raise B3DError("INVALID_ARGUMENT", "未知引擎管理操作。")
