"""在全新工作空間發布遷移版本。只看當前場景，歷史版本及來源建置鎖原封保留。"""
from __future__ import annotations

from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from uuid import uuid4

from . import B3DError, bundle, engine, forge_channel, migration_blender, store, studio


def _lock(info):
    return {k: info[k] for k in ("engine_id", "version", "build_id", "mode", "adapter_id",
                                  "asset_adapter_id", "profile") if k in info}


def _snapshot(root, expected):
    with closing(store.connect(root)) as db:
        db.execute("BEGIN")
        revision = store.head(db)
        if expected is not None and revision != expected:
            raise B3DError("REVISION_CONFLICT", "工作空間已有新版本，請重新預檢。")
        workspace_id = db.execute("SELECT workspace_id FROM workspace").fetchone()[0]
        missing = []
        if bundle._has(db, "bundle_missing"):
            missing.extend(json.loads(r[0]) for r in db.execute(
                "SELECT item FROM bundle_missing WHERE world_id IS NULL"))
        scenes = []
        if bundle._has(db, "studio_versions"):
            rows = db.execute("""SELECT * FROM studio_versions WHERE rowid IN
                              (SELECT max(rowid) FROM studio_versions GROUP BY scene_id)
                              ORDER BY scene_id""")
            for row in rows:
                data = json.loads(row["payload"])
                lock = data["source"]["engine"]
                scenes.append(dict(scene_id=row["scene_id"], kind="studio", row=dict(row),
                                   revision=row["revision"], lock=lock))
        for world in store.worlds(db):
            lock = world["artifacts"].get("engine") or world["model"].get("engine")
            scenes.append(dict(scene_id=world["scene_id"], kind="world", world=world,
                               revision=world["revision"], lock=lock))
        if bundle._has(db, "collab_conflicts"):
            missing.extend({"scene_id": r[0], "reason": "UNRESOLVED_CONFLICT"}
                           for r in db.execute("""SELECT DISTINCT scene_id FROM collab_conflicts
                                                 WHERE resolution IS NULL"""))
    return workspace_id, revision, missing, scenes


def _source_file(root, scene):
    if scene["kind"] == "studio":
        return studio._blend(root, scene["row"])
    path = (root / scene["world"]["artifacts"]["blend"]).resolve()
    if not path.is_relative_to(root / ".b3d") or not path.is_file():
        raise B3DError("MISSING_DEPENDENCY", "世界的原生檔遺失或不屬於工作空間。")
    return path


def _target(root, reference):
    info = forge_channel.resolve(root, reference)
    if not info.get("available"):
        raise B3DError("MISSING_DEPENDENCY", "目標引擎未安裝。", {"target": reference})
    engine.verify(info)
    if info.get("profile") != "official":
        with forge_channel._open(root) as db:
            if not forge_channel._validation(db, info)["passed"]:
                raise B3DError("CAPABILITY_UNAVAILABLE", "目標建置須先通過 engine test。",
                               {"build_id": info["build_id"], "suite": info.get("required_suite", "smoke")})
    return info


def _plan(root, reference, expected):
    wid, rev, missing, scenes = _snapshot(root, expected)
    target = _target(root, reference)
    engines = {target["build_id"]: target}
    items = []
    for scene in scenes:
        key = (scene["lock"] or {}).get("build_id")
        item = dict(scene_id=scene["scene_id"], kind=scene["kind"],
                    source_revision=scene["revision"], source_build_id=key)
        try:
            if not isinstance(key, str) or not key.startswith("sha256:"):
                raise B3DError("MISSING_DEPENDENCY", "缺少來源引擎鎖。")
            if key not in engines:
                # 只按本機已登錄的引擎識別查找，不執行匯入資料提供的路徑或腳本。
                engines[key] = forge_channel.resolve(root, key)
            src = engines[key]
            path = _source_file(root, scene)
            check = migration_blender.preflight(path, src, target)
            scene.update(source=src, file=path, check=check)
            item.update({k: check[k] for k in ("compatible", "can_bake", "missing_nodes",
                         "missing_files", "external_files", "losses", "source_sha256")})
            item["source_version"] = src.get("version")
            missing.extend({"scene_id": item["scene_id"], "file": name}
                           for name in check["missing_files"])
        except B3DError as exc:
            if exc.code not in ("NOT_FOUND", "REVISION_CONFLICT", "CAPABILITY_UNAVAILABLE",
                                "MISSING_DEPENDENCY"):
                raise
            missing.append({"scene_id": item["scene_id"], "source_build_id": key,
                            "code": exc.code, "reason": str(exc)})
            item.update(compatible=False, can_bake=False, missing_nodes=[], missing_files=[],
                        external_files=[], losses=["先補齊相同建置與完整原生檔才能檢查。"])
        items.append(item)
    compatible = not missing and all(i["compatible"] for i in items)
    can_bake = not missing and not compatible and all(i["compatible"] or i["can_bake"] for i in items)
    result = dict(workspace_id=wid, revision=rev, source_revision=rev, target=_lock(target),
                  compatible=compatible, can_bake=can_bake, items=items, missing=missing)
    return result, scenes, engines, target


def _install_locks(root, folder, engines, target):
    # 在同一台電腦建立新副本才複製已驗證的本機登錄。交換封裝不接受執行檔註冊。
    with forge_channel._open(folder) as dst, store.transaction(dst):
        for info in engines.values():
            engine.verify(info)
            forge_channel._save(dst, info)
        if target.get("profile") != "official":
            with forge_channel._open(root) as db:
                gate = forge_channel._validation(db, target)
                if not gate["passed"]:
                    raise B3DError("REVISION_CONFLICT", "目標引擎驗收狀態已改變。")
                row = db.execute("SELECT * FROM forge_tests WHERE id=?", (gate["test_id"],)).fetchone()
                dst.execute("INSERT INTO forge_tests(id,build,report,created) VALUES(?,?,?,?)", tuple(row))
    if target.get("profile") != "official":
        forge_channel.dispatch(folder, {"operation": "engine.promote",
                                       "parameters": {"build_id": target["build_id"]}})


def _append(folder, destination, scene, target, workspace_id, allow_bake):
    sid = scene["scene_id"]
    name = uuid4().hex
    is_studio = scene["kind"] == "studio"
    rel = Path(".b3d") / ("studio" if is_studio else "artifacts") / name
    directory = folder / rel
    directory.mkdir(parents=True)
    output = directory / "scene.blend"
    result = migration_blender.convert(scene["file"], scene["source"], target, output,
                                       allow_bake=allow_bake, plan=scene["check"])
    digest = result["output_sha256"]
    provenance = dict(source_workspace_id=workspace_id, source_revision=scene["revision"],
                      source_build_id=scene["source"]["build_id"], target_build_id=target["build_id"],
                      source_sha256=result["source_sha256"], output_sha256=digest,
                      baked=result["baked"], losses=scene["check"]["losses"])
    lock = _lock(target)
    if is_studio:
        data = studio.run_blender(sid, [], directory, blend=output, readonly=True, info=target)
        data["source"] = {"scene_id": sid, "parent_revision": scene["revision"], "engine": lock,
                          "steps": [], "provenance": {"migration": provenance}}
    with closing(store.connect(folder)) as db, store.transaction(db):
        revision = store.advance(db, actor="migration", operation="workspace.migrate",
                                 details={"scene_id": sid, **provenance})
        if is_studio:
            db.execute("INSERT INTO studio_versions VALUES (?,?,?,?,?)",
                       (sid, revision, rel.as_posix(), store._encode(data), digest))
        else:
            current = store.world(db, scene["world"]["world_id"])
            model = dict(current["model"], engine=lock)
            plan = dict(plan_id="plan_" + uuid4().hex, base_revision=revision, model=model,
                        world_id=current["world_id"], world_revision=current["world_revision"],
                        source=current["source"], provenance={"migration": provenance})
            store.save_plan(db, plan)
            artifacts = dict(current["artifacts"], blend=str(destination / rel / output.name),
                             engine=lock, migration=provenance)
            revision = store.publish(db, plan, artifacts)["revision"]
    return dict(scene_id=sid, revision=revision, sha256=digest, **provenance)


def _migrate(root, dest, report, scenes, engines, target, allow_bake):
    if report["missing"]:
        raise B3DError("MISSING_DEPENDENCY", "快照缺件或協作衝突尚未解決。", report)
    if not report["compatible"] and not (allow_bake and report["can_bake"]):
        raise B3DError("INCOMPATIBLE_ENGINE", "目標引擎無法無損開啟。請先查看預檢的損失清單。", report)
    if dest.exists() or dest.is_relative_to(root):
        raise B3DError("REVISION_CONFLICT", "請指定原工作空間外的新目錄。", {"path": str(dest)})
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
        folder, package = Path(stage) / "copy", Path(stage) / "bundle"
        folder.mkdir()
        package.mkdir()
        bundle._export(root, package, report["source_revision"])
        snapshot = bundle._import(package, folder, dest)
        if snapshot["missing"]:
            raise B3DError("MISSING_DEPENDENCY", "遷移期間封裝缺件。", snapshot)
        _install_locks(root, folder, engines, target)
        changes = [_append(folder, dest, scene, target, report["workspace_id"], allow_bake)
                   for scene in scenes]
        with closing(store.connect(folder)) as db:
            revision = store.head(db)
        for info in engines.values():
            engine.verify(info)
        with closing(store.connect(root)) as db, store.transaction(db):
            if store.head(db) != report["source_revision"] or dest.exists():
                raise B3DError("REVISION_CONFLICT", "來源或目的地已更動，請重新預檢。")
            folder.rename(dest)
    return dict(report, changes=changes, path=str(dest), revision=revision,
                rollback={"workspace": str(root), "revision": report["source_revision"]})


def dispatch(root, request):
    root = Path(root).resolve()
    params = request.get("parameters", {})
    op = request["operation"]
    if op not in ("workspace.preflight", "workspace.migrate"):
        raise B3DError("INVALID_ARGUMENT", "未知遷移操作。")
    try:
        dest = params.get("path")
        if op == "workspace.migrate" and (not isinstance(dest, str) or not dest.strip()):
            raise B3DError("INVALID_ARGUMENT", "請指定副本路徑。")
        plan = _plan(root, params.get("engine", "official"), request.get("base_revision"))
        if op == "workspace.preflight":
            return plan[0]
        return _migrate(root, Path(dest).expanduser().resolve(), *plan, params.get("allow_bake") is True)
    except (OSError, sqlite3.Error, KeyError, ValueError, TypeError) as exc:
        raise B3DError("EXECUTION_FAILED", "遷移失敗，沒有發布新工作空間。",
                       {"reason": str(exc)}) from exc
