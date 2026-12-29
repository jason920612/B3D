"""將世界編輯映射至 M8 場景。只保存不可變的映射及識別碼，事件與提交均由 M8 持有。"""
from collections import Counter
import json
import math
from pathlib import Path

from . import B3DError, game, m8_store as store, m8_sync, m8_sync_model


def _folder(root, branch):
    return game.data_root(root, branch) / "assets"


def _mounts(folder, world):
    pointer = folder / "worlds" / store.digest(world.encode())
    if not pointer.exists():
        return {world: {"asset_id": world}}
    manifest = store.manifest(folder, pointer.read_text("ascii"))
    if manifest["world_id"] != world:
        raise B3DError("INTEGRITY_ERROR", "世界與已發布清單不符。")
    sources = manifest["sources"]
    counts = Counter(item["asset_id"] for item in sources)
    mounts, seen = {}, Counter()
    for item in sources:
        scene = item["asset_id"]
        key = scene if counts[scene] == 1 else f"{scene}#{seen[scene]}"
        if key in mounts:
            raise B3DError("REVISION_CONFLICT", "場景掛載識別碼重複。", {"mount_id": key})
        seen[scene] += 1
        mounts[key] = {k: v for k, v in item.items() if k != "revision"}
    return mounts


def scenes(root, branch, world_id):
    return [m["asset_id"] for m in _mounts(_folder(root, branch), world_id).values()]


def _path(folder, kind, key):
    path = folder.parent / "editor" / "sync" / kind / store.checked(key)
    if path.resolve() != path:
        raise B3DError("PERMISSION_DENIED", "編輯紀錄不得透過連結重導。")
    return path


def _save(folder, kind, data):
    raw = store.encode(data)
    key = store.digest(raw)
    path = _path(folder, kind, key)
    if not path.exists():
        store.write(path, raw)
    store.load(path, key)
    return key


def _load(folder, kind, key):
    path = _path(folder, kind, key)
    if not path.is_file():
        raise B3DError("PLAN_EXPIRED" if kind == "plan" else "NOT_FOUND",
                       "找不到本分支的編輯紀錄。", {"kind": kind, "id": key})
    return json.loads(store.load(path, key))


def _layout(folder, worlds):
    return {world: _mounts(folder, world) for world in worlds}


def _ids(layout):
    return sorted({ref["asset_id"] for mounts in layout.values() for ref in mounts.values()})


def revisions(root, branch, targets):
    folder = _folder(root, branch)
    layout = _layout(folder, targets)
    heads = {scene: store.head(folder, scene) or "empty" for scene in _ids(layout)}
    if len(layout) == 1 and len(heads) == 1:
        return next(iter(heads.values()))
    return _save(folder, "base", dict(layout=layout, heads=heads))


def revision(root, branch, world_id):
    return revisions(root, branch, [world_id])


def _heads(folder, layout, base):
    ids = _ids(layout)
    if len(layout) == 1 and len(ids) == 1:
        if base == "empty":
            raise B3DError("NOT_FOUND", "請先匯入可寫場景。")
        return {ids[0]: base}
    record = _load(folder, "base", base)
    if record["layout"] != layout:
        raise B3DError("PLAN_EXPIRED", "工作基準與世界掛載不符，請重新整理。")
    return record["heads"]


def _sync(root, request, scene, base, **params):
    key = request.get("options", {}).get("idempotency_key") or request["request_id"]
    key = store.digest(store.encode(["editor", key, scene, params["action"]]))
    envelope = dict(request, operation="game.edit.sync", targets=[scene], base_revision=base,
                    parameters=dict(params, actor="editor"), options={"idempotency_key": key})
    return m8_sync.execute(root, envelope)["items"][0]


def _mapping(source, entity, field, layer):
    mapping = source["source_map"].get(entity, {})
    mode = mapping.get("fields", {}).get(field, {}).get("write")
    if field == "components":
        raise B3DError("CAPABILITY_UNAVAILABLE", "元件須從已登錄的領域動作編輯，不可整包取代。")
    if mode not in ("native_copy", "override", "instance"):
        raise B3DError("PERMISSION_DENIED", "來源未登錄可寫欄位。", {"resource_id": entity, "field": field})
    if layer not in ("override", mode) and not (layer == "source" and mode == "native_copy"):
        raise B3DError("PERMISSION_DENIED", "此來源不允許指定的寫入層。", {"write": mode})
    return {"resource_id": entity, "field": field, "layer": layer, "write": mode,
            "source": mapping.get("source"), "parent": source["asset"]["nodes"][entity].get("parent")}


def _dependencies(source):
    params = source["params"]
    return store.digest(store.encode([source["asset"].get("dependencies", []),
                                      params.get("build_id"), params.get("target_build_id")]))


def _groups(folder, layout, heads, changes):
    if {c["world_id"] for c in changes} != set(layout):
        raise B3DError("INVALID_ARGUMENT", "編輯清單必須與目標世界完全相符。")
    sources = {s: store.read(folder, s, rev) for s, rev in heads.items() if rev != "empty"}
    groups = {}
    for change in changes:
        world = change["world_id"]
        entity = change["resource_id"]
        candidates = [(mount, ref["asset_id"]) for mount, ref in layout[world].items()
                      if entity in sources.get(ref["asset_id"], {}).get("source_map", {})]
        if len(candidates) > 1 and not ("mount_id" in change and "scene_id" in change):
            raise B3DError("INVALID_ARGUMENT", "多重掛載須同時指定場景和掛載 ID。", {"mounts": candidates})
        matches = [(m, s) for m, s in candidates
                   if change.get("scene_id", s) == s and change.get("mount_id", m) == m]
        if len(matches) != 1:
            raise B3DError("NOT_FOUND", "資源不屬於此世界的指定掛載。", {"change": change})
        mount, scene = matches[0]
        field = change["field"]
        value = change["value"]
        space = None
        if field == "transform.world.translation_m":
            if not (isinstance(value, list) and len(value) == 3
                    and all(type(x) in (int, float) and abs(x) <= 1e30 and math.isfinite(x) for x in value)):
                raise B3DError("INVALID_ARGUMENT", "世界座標須為三個有限公尺數值。")
            transform = layout[world][mount].get("transform")
            value = m8_sync_model.local_position(sources[scene]["asset"], transform, entity, value)
            field, space = "position", "world"
        elif field == "transform.local.translation_m":
            field = "position"
        link = _mapping(sources[scene], entity, field, change["layer"])
        if field == "position":
            link.update(space=space or "local", input_m=change["value"], local_m=value)
        if scene not in groups:
            groups[scene] = dict(world_id=world, scene_id=scene, base_revision=heads[scene],
                                 dependency_digest=_dependencies(sources[scene]), changes=[], scope=[])
        group = groups[scene]
        if group["world_id"] != world:
            raise B3DError("INVALID_ARGUMENT", "同一共享來源請只列一次，先檢視其引用範圍。")
        group["scope"].append(dict(link, mount_id=mount))
        group["changes"].append(dict(entity_id=entity, field=field, value=value))
    for scene, group in groups.items():
        moved = {c["entity_id"] for c in group["changes"] if c["field"] in ("matrix", "position", "parent")}
        for link in group["scope"]:
            if link.get("space") != "world":
                continue
            parent = link["parent"]
            while parent is not None:
                if parent in moved:
                    raise B3DError("INVALID_ARGUMENT", "父級同時移動時請先提交父級，或使用局部座標。")
                parent = sources[scene]["asset"]["nodes"][parent].get("parent")
    return list(groups.values())


def _plan(root, request, group):
    proposal = _sync(root, request, group["scene_id"], group["base_revision"],
                     action="propose", changes=group["changes"])
    hot, invalidated = [], {"render"}
    for link in group["scope"]:
        if link["field"] in ("visible", "base_color"):
            hot.append(link)
        elif link["field"] in ("position", "matrix", "parent", "delete"):
            invalidated.update(("hierarchy", "physics", "navigation"))
    return dict(group, proposal_id=proposal["proposal_id"], revision=proposal["revision"],
                invalidated=sorted(invalidated), hot_update_candidates=hot)


def _commit(root, request, folder, group, action):
    scene = group["scene_id"]
    base = group["base_revision"]
    if action == "apply":
        current = store.read(folder, scene)
        frozen = group.get("dependency_digest") or _dependencies(store.read(folder, scene, base))
        if _dependencies(current) != frozen:
            raise B3DError("PLAN_EXPIRED", "固定依賴或求值建置已更新。", {"scene_id":scene})
        for link in group["scope"]:
            entity = link["resource_id"]
            if entity in current["source_map"]:
                check = _mapping(current, entity, link["field"], link["layer"])
                if check["source"] != link["source"] or check["write"] != link["write"]:
                    raise B3DError("PLAN_EXPIRED", "生成鍵或來源寫入方式已更新。", {"resource_id": entity})
        pid = group["proposal_id"]
    else:
        proposal = _sync(root, request, scene, base, action="propose", undo=group["transaction_id"])
        pid, base = proposal["proposal_id"], proposal["base_revision"]
    event = _sync(root, request, scene, base, action="commit", proposal_id=pid)
    return dict(event, world_id=group["world_id"], compile_required=not event["unchanged"])


def execute(root: Path, request: dict):
    branch, targets = request.get("branch", "main"), request["targets"]
    folder, params = _folder(root, branch), request["parameters"]
    action, base = request["operation"].split(".")[-1], request["base_revision"]
    layout = _layout(folder, targets)
    if action == "plan":
        groups = _groups(folder, layout, _heads(folder, layout, base), params["changes"])
    else:
        kind = "plan" if action == "apply" else "edit"
        key = params[kind + "_id"]
        # 經 game.edit.resolve 提交的交易只有 M8 識別碼。限定唯一場景後沿用原日誌。
        if action == "undo" and key.startswith("tx_") and len(layout) == len(_ids(layout)) == 1:
            record = dict(layout=layout, action="apply", groups=[
                dict(world_id=targets[0], scene_id=_ids(layout)[0], transaction_id=key)])
        else:
            record = _load(folder, kind, key)
        if layout != record["layout"]:
            raise B3DError("PLAN_EXPIRED", "世界目標或掛載已變動，請重新規劃。")
        if action == "apply":
            if record["base_revision"] != base:
                raise B3DError("REVISION_CONFLICT", "提交必須引用規劃時的基準。")
            groups = record["groups"]
        else:
            if (action == "redo") != (record["action"] == "undo"):
                raise B3DError("INVALID_ARGUMENT", "重做須引用已成功撤銷的編輯，撤銷須引用正向編輯。")
            heads = _heads(folder, layout, base)
            groups = [dict(item, base_revision=heads[item["scene_id"]]) for item in record["groups"]]
    if request.get("options", {}).get("atomic") and len(groups) > 1:
        raise B3DError("CAPABILITY_UNAVAILABLE", "M8 僅能對單一來源進行原子提交。")
    items, good, errors = [], [], []
    for group in groups:
        world, scene = group["world_id"], group["scene_id"]
        try:
            item = (_plan(root, request, group) if action == "plan" else
                    _commit(root, request, folder, group, action))
            good.append(item)
            items.append(dict(item, target=world))
        except B3DError as exc:
            errors.append(exc)
            items.append(dict(target=world, world_id=world, scene_id=scene,
                              error=dict(code=exc.code, message=str(exc), retryable=exc.retryable,
                                         details={k: v for k, v in exc.details.items() if k != "items"})))
    result = dict(items=items, revision=revisions(root, branch, targets),
                  metrics={"succeeded": len(good), "failed": len(errors)})
    if good and (not errors or action != "plan"):
        kind = "plan" if action == "plan" else "edit"
        saved = good if kind == "plan" else [
            {k: row[k] for k in ("world_id", "scene_id", "transaction_id")} for row in good]
        key = _save(folder, kind, dict(groups=saved, layout=layout, action=action, base_revision=base))
        result[kind + "_id"] = key
        for item in items:
            if "error" not in item:
                item[kind + "_id"] = key
    if errors:
        if len(items) == 1:
            exc = errors[0]
            raise B3DError(exc.code, str(exc), {**exc.details, **result}, exc.retryable)
        raise B3DError("PARTIAL" if good else errors[0].code, "部分場景未完成，請檢視逐項結果。", result)
    return result
