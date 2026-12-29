"""私人編輯階段。共享來源的版本與寫入一律委派 M8 同步。"""
from contextlib import closing
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
from uuid import uuid4

from b3d import B3DError, game, m8_store
from b3d.game_commands_m18 import PANELS
from .actions import actions, digest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def _id(prefix):
    return prefix + "_" + uuid4().hex


def _scene(root, branch, world, selected=None):
    from b3d.game_editor_sync import scenes, revision
    mounts = scenes(root, branch, world)
    scene = selected or mounts[0]
    if scene not in mounts:
        raise B3DError("NOT_FOUND", "指定場景未掛載至此世界。")
    folder = game.data_root(root, branch) / "assets"
    head = m8_store.head(folder, scene)
    source = m8_store.read(folder, scene, head) if head else {}
    return {**source.get("asset", {"nodes": {}}), "source_map": source.get("source_map", {}),
            "world_id": world, "scene_id": scene, "mounts": mounts,
            "revision": revision(root, branch, world), "asset_revision": head}


def _save(db, state):
    state.update(checkpoint_id=_id("cp"), saved_at=time.time(), draft_digest=digest(state["changes"]))
    db.execute("INSERT INTO checkpoints(session,cp,state) VALUES(?,?,?)",
               (state["editor_session_id"], state["checkpoint_id"], json.dumps(state)))
    return state


def _load(db, sid, cp=None):
    row = db.execute("SELECT state FROM checkpoints WHERE session=? AND (? IS NULL OR cp=?) "
                     "ORDER BY rowid DESC LIMIT 1", (sid,cp,cp)).fetchone()
    if not row:
        raise B3DError("NOT_FOUND", "此分支找不到編輯階段或檢查點。", {"editor_session_id":sid})
    return json.loads(row[0])


def _launch(config, params, folder):
    surface = config["surface"]
    config_path = folder / "config.json"
    ready = folder / "ready"
    config["ready"] = str(ready)
    if surface == "blender":
        binary = params.get("blender") or shutil.which("blender") or ROOT / ".runtime/blender/blender.exe"
        command = [str(binary), "--factory-startup", "--disable-autoexec"]
        if params.get("blend_file"):
            blend = Path(params["blend_file"]).resolve(strict=True)
            if blend.suffix.lower() != ".blend":
                raise B3DError("INVALID_ARGUMENT", "請指定 Blender 原生檔。")
            copy = folder / "working.blend"
            shutil.copy2(blend, copy)
            config["blend_file"] = str(copy)
            command.append(str(copy))
        command += ["--python", str(HERE / "blender.py"), "--", str(config_path)]
    else:
        command = [sys.executable, str(HERE / "desktop.py"), str(config_path)]
    m8_store.write(config_path, m8_store.encode(config))
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    for key in ("PYTHONHOME","PYTHONPATH"):
        env.pop(key, None)
    with (folder / "startup.log").open("wb") as log:
        proc = subprocess.Popen(command, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                env=env, start_new_session=os.name != "nt",
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    deadline = time.monotonic() + (300 if surface == "blender" else 90)
    while not ready.exists():
        if proc.poll() is not None or time.monotonic() > deadline:
            if proc.poll() is None:
                proc.terminate()
            raise B3DError("CAPABILITY_UNAVAILABLE", "無法連接編輯器視窗。", {"log":str(folder/"startup.log")})
        time.sleep(.1)
    return proc.pid


def _open(root, branch, db, folder, targets, params, launch):
    from b3d.game_editor_sync import revision, revisions
    surface = params.get("surface","blender")
    items = []
    with db:
        for world in targets:
            sid = _id("editor")
            items.append(_save(db, dict(editor_session_id=sid, working_copy=_id("copy"), world_id=world,
                revision=revision(root, branch, world), panel=params["panel"], surface=surface, cursor=0,
                changes=[], tasks=[], pending=[], views=[], selection=[], layout_id="default")))
    journal = folder / _id("window")
    journal.mkdir()
    config = dict(workspace=str(root.resolve()), branch=branch, targets=targets, panel=params["panel"],
                  revision=revisions(root, branch, targets), surface=surface, python=sys.executable,
                  editor_session_ids=[item["editor_session_id"] for item in items], journal=str(journal))
    if launch:
        try:
            pid = _launch(config, params, journal)
        except OSError as exc:
            raise B3DError("CAPABILITY_UNAVAILABLE", "編輯器或其來源不可用。", {"reason":str(exc)}) from exc
        return {"items":items, "pid":pid, "config":config}
    return {"items":items, "config":config}


def _update(root, branch, db, operation, sid, params):
    from b3d.game_editor_sync import revision
    state = _load(db, sid, params.get("checkpoint_id"))
    world = state["world_id"]
    if operation == "layout":
        state.update(params)
        state["missing_panels"] = [v["panel"] for v in state["views"]
                                   if "panel" in v and v["panel"] not in PANELS]
    elif operation == "checkpoint":
        if params.get("expected_checkpoint",state["checkpoint_id"]) != state["checkpoint_id"]:
            raise B3DError("REVISION_CONFLICT","草稿已由另一個視圖更新。")
        state.update({k:v for k,v in params.items() if k != "expected_checkpoint"})
        state["changes"] = [c for c in state["changes"] if c.get("world_id",world)==world]
    else:
        current = revision(root, branch, world)
        state["current_revision"] = current
        state["requires_revalidation"] = current != state["revision"] or bool(state["changes"])
        if operation == "inspect":
            offset, limit = params.get("offset",0), params.get("limit",100)
            state["change_count"] = len(state["changes"])
            state["changes"] = state["changes"][offset:offset+limit]
            fields = params.get("fields")
            return {k:v for k,v in state.items() if not fields or k in fields or k == "editor_session_id"}
        state.update(recovered_from=state["checkpoint_id"], editor_session_id=_id("editor"),
                     working_copy=_id("copy"), missing=[])
        for change in state["changes"]:
            resource = change.get("resource_id")
            if resource:
                try:
                    scene = _scene(root, branch, world, change.get("scene_id"))
                    if resource not in scene["source_map"]:
                        state["missing"].append(resource)
                except B3DError:
                    state["missing"].append(resource)
    return _save(db, state)


def _history(db, targets, params):
    offset, limit = params.get("offset",0), params.get("limit",100)
    rows = db.execute("SELECT state FROM checkpoints ORDER BY rowid DESC")
    items = []
    for row in rows:
        state = json.loads(row[0])
        if state["world_id"] not in targets:
            continue
        if offset:
            offset -= 1
            continue
        items.append({key:state[key] for key in ("editor_session_id","checkpoint_id","world_id",
            "revision","panel","surface","saved_at","draft_digest","working_copy")} |
            {"change_count":len(state["changes"])})
        if len(items) >= limit:
            break
    return {"items":items}


def execute(root, request):
    op = request["operation"].rsplit(".",1)[1]
    params = request["parameters"]
    branch = request.get("branch", "main")
    targets = request.get("targets", [])
    if op == "actions":
        rows = actions(params.get("panel"))
        return {"items":rows, "digest":digest(rows)}
    if op == "scene":
        from b3d.game_editor_sync import revisions
        base = revisions(root, branch, targets)
        items = [_scene(root, branch, w, params.get("scene_id")) for w in targets]
        if revisions(root, branch, targets) != base:
            raise B3DError("REVISION_CONFLICT", "讀取期間來源已變更，請重新載入。")
        return {"items":items, "revision":base}
    folder = game.data_root(root, branch) / "editor"
    if folder.resolve() != folder or (folder / "sessions.sqlite3").is_symlink():
        raise B3DError("PERMISSION_DENIED","工作副本不能使用連結。")
    folder.mkdir(parents=True,exist_ok=True)
    if op == "parity":
        from .parity import compare
        return compare(root, branch, folder, targets, params["panels"])
    with closing(sqlite3.connect(folder / "sessions.sqlite3", timeout=15)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS checkpoints(session TEXT,cp TEXT UNIQUE,state TEXT)")
        db.execute("CREATE INDEX IF NOT EXISTS by_session ON checkpoints(session)")
        if op in ("open","attach"):
            return _open(root, branch, db, folder, targets, params, op=="open")
        if op == "history":
            return _history(db,targets,params)
        with db:
            if op != "inspect":
                db.execute("BEGIN IMMEDIATE")
            items = [_update(root,branch,db,op,sid,params) for sid in targets]
        result = {"items":items}
        if op == "recover" and "surface" in params:
            state = items[0]
            journal = folder / _id("window")
            journal.mkdir()
            config = dict(workspace=str(root.resolve()), branch=branch, targets=[state["world_id"]],
                          panel=state["panel"], revision=state["revision"], surface=params["surface"],
                          editor_session_ids=[state["editor_session_id"]], python=sys.executable,
                          recovered=items, journal=str(journal))
            try:
                result.update(pid=_launch(config,params,journal),config=config)
            except OSError as exc:
                raise B3DError("CAPABILITY_UNAVAILABLE","無法啟動已復原工作區。",{"reason":str(exc)}) from exc
        return result
