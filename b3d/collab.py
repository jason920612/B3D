"""Local Blender collaboration sessions. Never open the source artifact in a writable GUI."""

import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import time
from uuid import uuid4

from . import B3DError, collab_store, engine


def _read(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def _sessions(root, scene_id):
    """Only report sessions with a recent GUI heartbeat, never infer ownership from a PID."""
    sessions = []
    for config in (root / ".b3d" / "sessions").glob("gui_*/config.json"):
        status_path = config.with_name("status.json")
        try:
            if time.time() - status_path.stat().st_mtime > 15:
                continue
        except OSError:
            continue
        data = _read(config)
        if data.get("scene_id") == scene_id:
            status = _read(status_path)
            public = ("status", "revision", "updated_at", "warning", "locked_facades", "error")
            sessions.append({k: data.get(k) for k in ("session_id", "actor", "blend")} |
                            {k: status[k] for k in public if k in status})
    return sessions


def _start(root: Path, scene_id: str, actor: str, mode: str, probe: Path | None,
           *, state=None, angle="perspective"):
    if state is None:
        state = collab_store.status(root, scene_id)
    if mode == "export" and state["conflicts"]:
        raise B3DError("REVISION_CONFLICT", "請先解決共同編輯衝突，再匯出。",
                       {"conflicts": state["conflicts"]})
    if not isinstance(actor, str) or not actor.strip():
        raise B3DError("INVALID_ARGUMENT", "請提供操作者名稱。")
    if not state.get("blend"):
        raise B3DError("NOT_FOUND", "缺少此場景的建置原件。")
    source = Path(state["blend"])
    if not source.is_file():
        raise B3DError("NOT_FOUND", "找不到原生場景。", {"path": str(source)})
    with engine.workspace(root):
        info = engine._require(state.get("engine"))
    session_id = mode + "_" + uuid4().hex
    directory = root / ".b3d" / "sessions" / session_id
    directory.mkdir(parents=True, exist_ok=False)
    blend = directory / "scene.blend"
    preview = directory / "preview.png"
    config = directory / "config.json"
    result = {"scene_id": scene_id, "session_id": session_id, "blend": str(blend),
              "revision": state["revision"], "world_revision": state["world_revision"],
              "config": str(config)}
    payload = dict(result, root=str(root), actor=actor, mode=mode, fields=state["fields"], angle=angle,
                   preview=str(preview), source=str(source))
    config.write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    cmd = [info["path"], "--factory-startup", "--disable-autoexec"]
    if mode != "gui":
        cmd.append("--background")
    cmd += ["--threads", str(engine._threads()), "--python-exit-code", "1",
            *engine.bootstrap(info)]
    if mode == "gui":
        shutil.copyfile(source, blend)
        cmd.append(str(blend))
    else:
        cmd.append(str(source))
    cmd += ["--python", str(Path(__file__).resolve().with_name("bridge_gui.py"))]
    # Only the independent test harness provides a probe. CLI requests cannot add scripts.
    if probe:
        cmd += ["--python", str(probe.resolve(strict=True))]
    cmd += ["--", str(config)]
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BLENDER_", "PYTHON"))}
    env.update(BLENDER_USER_RESOURCES=str(directory / "prefs"), TMP=str(directory),
               TEMP=str(directory), TMPDIR=str(directory))
    logpath = directory / "blender.log"
    with logpath.open("wb") as log:
        engine.verify(info)
        child = subprocess.Popen(cmd, cwd=directory, env=env, creationflags=engine._FLAGS,
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    status_path = directory / "status.json"
    if mode == "gui":
        # A ready acknowledgement distinguishes an attached bridge from a launched executable.
        deadline = time.monotonic() + 45
        while child.poll() is None and time.monotonic() < deadline:
            status = _read(status_path)
            if status.get("status") in {"ready", "conflict", "stale"}:
                return dict(result, pid=child.pid, status=status["status"])
            if status.get("status") == "failed":
                break
            time.sleep(.15)
        else:
            if child.poll() is None:
                raise B3DError("WAIT_TIMEOUT", "尚未收到 GUI 橋接確認，請檢查工作階段。",
                               dict(result, pid=child.pid, log=str(logpath)))
    else:
        try:
            child.wait(timeout=600)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            raise B3DError("WAIT_TIMEOUT", "協作匯出逾時。", {"log": str(logpath)})
        if child.returncode == 0 and _read(status_path).get("status") == "ready":
            engine._check_output(blend)
            engine._check_output(preview)
            return dict(result, preview=str(preview))
    raise B3DError("EXECUTION_FAILED", "Blender 協作橋接執行失敗。",
                   dict(result, log=str(logpath), returncode=child.poll()))


def launch(root: Path, scene_id: str, actor: str, *, probe: Path | None = None):
    return _start(root.resolve(), scene_id, actor, "gui", probe)


def capture(root: Path, world: dict, angle: str) -> dict | None:
    """Use the immutable build directly until this scene has an overlay."""
    scene_id = world["scene_id"]
    state = collab_store.status(root, scene_id)
    if state["world_revision"] != world["world_revision"]:
        raise B3DError("REVISION_CONFLICT", "拍攝前世界已重新發布，請重新查詢。",
                       {"scene_id": scene_id, "world_revision": state["world_revision"]})
    if not collab_store._overrides(state["history"]) and not state["conflicts"]:
        return None
    result = _start(root, scene_id, "capture", "export", None, state=state, angle=angle)
    with Path(result["preview"]).open("rb") as image:
        image.seek(16)
        width, height = struct.unpack(">II", image.read(8))
    return {"scene_id": scene_id, "artifact_id": "image_" + result["session_id"],
            "revision": state["revision"], "source_revision": world["revision"],
            "world_revision": world["world_revision"], "layer": "collaboration",
            "angle": angle, "path": result["preview"], "format": "png",
            "width": width, "height": height}


def dispatch(root: Path, request: dict) -> dict:
    root = root.resolve()
    targets = request.get("targets", [])
    if len(targets) != 1:
        raise B3DError("INVALID_ARGUMENT", "協作操作需指定一個已發布場景。")
    scene = targets[0]
    op = request["operation"]
    p = request.get("parameters", {})
    try:
        if op == "collab.status":
            return dict(collab_store.status(root, scene), sessions=_sessions(root, scene))
        if op == "collab.edit":
            if not request.get("base_revision"):
                raise B3DError("INVALID_ARGUMENT", "共同編輯必須指定基準版本。")
            return collab_store.edit(root, scene, p["actor"], request.get("base_revision"),
                                     p["object"], p["field"], p["value"])
        if op == "collab.undo":
            return collab_store.undo(root, scene, p["actor"], p["edit_id"])
        if op == "collab.resolve":
            return collab_store.resolve(root, scene, p["actor"], p["conflict_id"], p["choice"])
        if op == "collab.open":
            return launch(root, scene, p["actor"])
        if op == "collab.export":
            return _start(root, scene, "export", "export", None)
    except KeyError as exc:
        raise B3DError("INVALID_ARGUMENT", "缺少必要欄位。", {"field": str(exc)}) from exc
    except OSError as exc:
        raise B3DError("EXECUTION_FAILED", f"協作工作階段失敗，{exc}") from exc
    raise B3DError("INVALID_ARGUMENT", "未支援的協作操作。", {"operation": op})
