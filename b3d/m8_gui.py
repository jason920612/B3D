"""啟動一份已鎖定的 Blender 工作副本，保留可重送的協議紀錄。"""
import json
import math
import os
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from . import B3DError, engine


def _directory(working_copy):
    path = Path(working_copy).resolve()
    return path.parent / (path.name + ".gui")


def write(path, data):
    stage = path.with_suffix("." + uuid4().hex + ".tmp")
    stage.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf8")
    stage.replace(path)


def disconnect(working_copy):
    directory = _directory(working_copy)
    if directory.exists():
        (directory / "detach").touch()


def launch(root, branch, scene_id, engine_info, working_copy, connection_id, revision,
           *, fields, cursor, scene=None, dependencies=None, probe=None):
    """probe 僅供同程序獨立驗收使用，永不接受 CLI 指定腳本。"""
    root = Path(root).resolve()
    path = Path(working_copy).resolve(strict=True)
    if not path.is_relative_to(root / ".b3d") or path.suffix.lower() != ".blend":
        raise B3DError("PERMISSION_DENIED", "只能開啟工作空間內的遊戲原生工作副本。")
    with engine.workspace(root):
        info = engine._require(engine_info)
    directory = _directory(path)
    directory.mkdir(exist_ok=False)
    config = directory / "config.json"
    status = directory / "status.json"
    write(config, dict(workspace=str(root), branch=branch, scene_id=scene_id, scene=scene,
                       working_copy=str(path), connection_id=connection_id, revision=revision,
                       fields=fields, cursor=cursor, dependencies=dependencies or [],
                       python=sys.executable, build_id=info["build_id"]))
    cmd = [info["path"], "--factory-startup", "--disable-autoexec", "--threads", str(engine._threads()),
           "--python-exit-code", "1", *engine.bootstrap(info), str(path), "--python",
           str(Path(__file__).resolve().with_name("m8_gui_addon.py"))]
    if probe:
        cmd.extend(["--python", str(Path(probe).resolve(strict=True))])
    cmd.extend(["--", str(config)])
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BLENDER_", "PYTHON"))}
    env.update(BLENDER_USER_RESOURCES=str(directory / "prefs"),
               TEMP=str(directory), TMP=str(directory), TMPDIR=str(directory))
    engine.verify(info)
    with (directory / "blender.log").open("xb") as log:
        child = subprocess.Popen(cmd, cwd=directory, env=env, creationflags=engine._FLAGS,
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    deadline = time.monotonic() + 180
    state = {}
    while time.monotonic() < deadline and child.poll() is None:
        if status.exists():
            state = json.loads(status.read_text(encoding="utf8"))
            if state.get("status") == "ready":
                return dict(gui_config=str(config), gui_pid=child.pid, gui_status=str(status))
            if state.get("status") == "failed":
                break
        time.sleep(.1)
    disconnect(path)
    if child.poll() is None:
        child.terminate()
    raise B3DError("CAPABILITY_UNAVAILABLE", "Blender 未能開啟工作副本。",
                   dict(log=str(directory / "blender.log"), status=state))


def equal(a, b):
    if isinstance(a, (float, int)) and isinstance(b, (float, int)):
        return math.isclose(a, b, abs_tol=1.e-7, rel_tol=2.e-7)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(equal(v, b[k]) for k, v in a.items())
    return a == b


def delta(base, local):
    """以顯示值比較，避免重送 Blender 的浮點捨入與位置別名。"""
    changes = []
    for key, old in base.items():
        current = local.get(key)
        if current is None:
            changes.append(dict(entity_id=key, field="delete", value=True))
            continue
        for field, value in current.items():
            if field == "position" and "matrix" in current:
                continue
            if not equal(old.get(field), value):
                changes.append(dict(entity_id=key, field=field, value=value))
    return changes


def packet(config, operation, target, params, base=None):
    uid = "gui_" + uuid4().hex
    request = dict(protocol="1.0", request_id=uid, workspace=config["workspace"],
                   branch=config["branch"], operation=operation, targets=[target],
                   parameters=params, options={"idempotency_key": uid})
    if base:
        request["base_revision"] = base
    if operation == "game.render.inspect":
        request.pop("targets")
        request.pop("options")
    return request


def pick(root, manifest, instance, asset_id, revision, x, y):
    """只從有摘要的已發布 ID 平面解析。回到同一個場景版本的永久 ID。"""
    from . import m8_store
    if manifest["instance_id"] != instance:
        raise ValueError("該視角屬於其他試玩實例。")
    width, height = manifest["width"], manifest["height"]
    if not (0 <= x < width and 0 <= y < height):
        raise ValueError("像素超出畫面。")
    version = manifest["module_lock"]["manifest_digest"]
    if manifest.get("manifest_digest", version) != version:
        raise ValueError("視角臨時替換了內容，無法定位試玩物件。")
    package = m8_store.manifest(root / "assets", version)
    sources = package["sources"]
    if not m8_store.local_sources(root / "assets", version, package, asset_id, revision):
        raise ValueError("試玩與工作副本的資產版本不一致。")
    plane = manifest["planes"]["instance_id"]
    path = (root / plane["path"]).resolve(strict=True)
    if not path.is_relative_to(root.resolve()) or path.stat().st_size != 4 * width * height:
        raise ValueError("物件 ID 平面路徑或檔案大小不符。")
    data = path.read_bytes()
    if sha256(data).hexdigest() != plane["digest"]:
        raise ValueError("物件 ID 平面摘要不符。")
    start = 4 * (y * width + x)
    hit = int.from_bytes(data[start:start+4], "little")
    prefix = asset_id + "::" if len(sources) > 1 else ""
    keys = [item["entity_id"][len(prefix):] for item in manifest["mapping"]
            if item["instance_id"] == instance and item["id"] == hit and item["entity_id"].startswith(prefix)]
    if not hit or len(keys) != 1:
        raise ValueError("此像素沒有命中工作副本內唯一物件。")
    return keys[0]
