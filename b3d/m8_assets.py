"""M8 創作端命令。場景目標對應永久資產，世界目標對應編譯包。"""
from contextlib import closing
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

from . import B3DError, game
from . import m8_store as store
from .m8_compile import compile_assets, validate


def adapter(fmt):
    if fmt == "blend":
        from . import m8_blend
        return m8_blend
    from . import m8_exchange
    return m8_exchange


def reapply_generated(key, model, changes, path, p, tmp):
    """重建後只重放遊戲覆寫。M2 日誌已在匯出時合成。"""
    from . import m8_sync_model as edits
    entry = {"asset":model,"source_map":store.source_mapping(key,model)}
    current = edits.fields(model)
    pending, apply = [], []
    for change in changes:
        entity, field = change["entity_id"],change["field"]
        if field=="delete" and entity not in current:
            continue
        if (field not in current.get(entity,{})
                or entry["source_map"][entity]["fields"]["matrix"]["write"]!="override"):
            pending.append(change)
        elif current[entity][field]!=change["value"]:
            apply.append(change)
    if pending:
        raise B3DError("REVISION_CONFLICT","重建後覆寫找不到可寫的生成物。",{"pending":pending})
    if not apply:
        return model,path
    candidate = edits.apply(entry,apply)
    if p["format"]!="blend":
        return candidate,path
    from . import m8_blend
    store.load(path,p["input_digest"])
    destination = Path(tmp,"with-overrides.blend")
    candidate = m8_blend.apply_edits(path,destination,apply,p)
    candidate["metadata"]["original_sha256"] = model["metadata"]["source_sha256"]
    candidate["dependencies"] = model.get("dependencies",[])
    p["input_digest"] = store.digest(destination.read_bytes())
    return candidate,destination


def import_source(root, folder, key, p, base, cancelled):
    prior = store.read(folder,key,base) if base else {}
    previous = prior.get("asset")
    if store.head(folder,key) != base:
        raise B3DError("REVISION_CONFLICT", "請以目前來源版本為基準。", {"asset_id":key})
    if "studio_scene" in p:
        from . import studio
        if "path" in p or "collab_scene" in p or p["format"]!="blend" or not p.get("studio_revision"):
            raise B3DError("INVALID_ARGUMENT","原生場景請指定 studio_scene、studio_revision 和 blend 格式。")
        scene = studio.inspect(root,p["studio_scene"],p["studio_revision"])
        source = scene.get("source",{})
        build = source.get("engine",{}).get("build_id")
        if not build:
            raise B3DError("MISSING_DEPENDENCY","原生場景缺少引擎鎖。")
        if p.get("build_id",build)!=build:
            raise B3DError("REVISION_CONFLICT","指定建置與原生來源版本不一致。",{"expected":build})
        p.update(path=scene["artifacts"]["blend"],studio_source=source,build_id=build)
    if "collab_scene" in p:
        from . import collab, collab_store, store as workspace_store
        if "path" in p or p["format"] != "blend":
            raise B3DError("INVALID_ARGUMENT", "協作匯入請只指定 collab_scene 和 blend 格式。")
        scene = p["collab_scene"]
        state = collab_store.status(root,scene)
        if p.get("collab_revision") != state["revision"]:
            raise B3DError("REVISION_CONFLICT","請指定協作日誌截止版本。", {"current":state["revision"]})
        with closing(workspace_store.connect(root)) as db:
            world = workspace_store.read_worlds(db,state["revision"],[scene[:-5]],0,1)[0]
        if world["world_revision"]!=state["world_revision"]:
            raise B3DError("REVISION_CONFLICT","世界版本與協作截止版本不一致。")
        exported = collab._start(root,scene,"game.asset.import","export",None,state=state)
        p.update(path=exported["blend"], world_revision=state["world_revision"],
                 world_source={k:v for k,v in world.items() if k not in ("artifacts","model")},
                 bindings=state["bindings"],overrides=state["fields"],history=state["history"])
        if (state.get("engine") or {}).get("build_id"):
            p["build_id"] = state["engine"]["build_id"]
    if not p.get("path"):
        raise B3DError("INVALID_ARGUMENT","請指定 path 或 collab_scene。")
    path = (root/p["path"]).resolve()
    if not path.is_file():
        raise B3DError("MISSING_DEPENDENCY","找不到輸入檔。",{"chain":[key,str(path)]})
    dep = (root/p["dependency_root"]).resolve() if "dependency_root" in p else path.parent
    p.update(workspace=str(root),dependency_root=str(dep),input_digest=store.digest(path.read_bytes()))
    if previous is not None:
        p["previous"] = previous
    with TemporaryDirectory(prefix="b3d-source-") as tmp:
        packed = Path(tmp,"packed.blend")
        if p["format"] == "blend":
            p["packed_output"] = str(packed)
        options = dict(p, portable_namespace=key) if p.get("portable") and p["format"] != "blend" else p
        model = adapter(p["format"]).import_asset(path,options)
        p.pop("packed_output",None)
        validate(model)
        for item in model.get("dependencies",[]):
            if item.get("sha256") and item.get("path"):
                dependency = (dep/item["path"]).resolve()
                if dependency != path and not dependency.is_relative_to(dep):
                    raise B3DError("PERMISSION_DENIED","依賴檔超出指定根目錄。")
                store.pin(folder,dependency,item["sha256"])
        meta = model.get("metadata",{})
        if "build_id" in meta:
            p["build_id"] = meta["build_id"]
        if packed.is_file():
            store.pin(folder,path,p["input_digest"])
            p["input_digest"] = meta["packed_sha256"]
            path = packed
        changes = prior.get("params",{}).get("generated_overrides",[])
        if changes:
            store.pin(folder,path,p["input_digest"])
            model,path = reapply_generated(key,model,changes,path,p,tmp)
            p["generated_overrides"] = changes
            validate(model)
        if cancelled():
            raise B3DError("CANCELLED","已在來源發布前取消。")
        entry = store.publish(folder,key,model,path,p,base)
    return dict(asset_id=key,revision=entry["revision"],source_digest=entry["source_digest"],
                original_digest=meta.get("source_sha256",entry["source_digest"]),
                metadata=meta,dependencies=model.get("dependencies",[]),losses=model.get("losses",[]),
                entities=list(model["nodes"]))


def inspect(folder,entry,p):
    start, limit = p.get("offset",0),p.get("limit",100)
    with closing(store.index(folder)) as db:
        rows = db.execute("SELECT world, manifest FROM refs WHERE id=? AND revision=? "
                          "ORDER BY world, manifest LIMIT ? OFFSET ?",
                          (entry["asset_id"],entry["revision"],limit+1,start)).fetchall()
    data = {k:entry[k] for k in ("asset_id","revision","base_revision","source_digest","source_map","params")}
    if p.get("include_asset"):
        data["asset"] = entry["asset"]
    data.update(metadata=entry["asset"].get("metadata",{}),losses=entry["asset"].get("losses",[]),
                dependencies=entry["asset"].get("dependencies",[]),
                references=[dict(world_id=w,manifest_digest=m) for w,m in rows[:limit]],
                next_offset=start+limit if len(rows)>limit else None)
    return data


def one(root, folder, req, target):
    p = dict(req["parameters"])
    rid = req["request_id"]
    def cancelled():
        return bool(re.fullmatch("game_[a-f0-9]{32}",rid)) and (folder.parent/(rid+".cancel")).exists()
    if cancelled():
        raise B3DError("CANCELLED","尚未派送。",{"phase":"queued"})
    op = req["operation"]
    if op == "game.asset.import":
        return import_source(root,folder,target,p,req.get("base_revision"),cancelled)
    if op == "game.asset.compile":
        p.pop("workers", None)
        if "sources_by_world" in p:
            p["sources"] = p.pop("sources_by_world")[target]
        if "package_path" in p:
            if len(req["targets"])!=1 or not p.get("release"):
                raise B3DError("INVALID_ARGUMENT","攜出包須指定單一世界及 release。")
            p["package_path"] = (root/p["package_path"]).absolute()
        return compile_assets(folder,target,p,cancelled)
    entry = store.read(folder,target,p.get("revision"))
    if op == "game.asset.inspect":
        return inspect(folder,entry,p)
    if op != "game.asset.export":
        raise B3DError("INVALID_ARGUMENT","無此資產命令。")
    path = (root / p["path"]).absolute()
    if path.exists() or path.is_symlink():
        raise B3DError("REVISION_CONFLICT","匯出目的地必須為新檔。")
    p["workspace"] = str(root)
    baked = []
    if p["format"]!="blend":
        for key,node in entry["asset"]["nodes"].items():
            source = node.get("source",{})
            if source.get("geometry_nodes"):
                if not source.get("can_bake") or not p.get("allow_bake"):
                    raise B3DError("INCOMPATIBLE_ENGINE","匯出節點需要經驗證且明示授權的烘焙路線。",
                                   {"entity_id":key,"nodes":source["geometry_nodes"]})
                baked.append(dict(entity_id=key,action="baked_static_mesh",nodes=source["geometry_nodes"]))
    report = adapter(p["format"]).export_asset(entry["asset"],path,p)
    report.setdefault("losses",[]).extend(baked)
    return dict(asset_id=target,revision=entry["revision"],path=str(path),report=report)


def ordered_batch(targets, workers, run):
    if workers <= 1:
        return [run(target) for target in targets]
    # Keep the queue bounded even for large requests. Completed items are
    # indexed by request position, not by thread or completion order.
    items = [None] * len(targets)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        running = {}
        cursor = 0
        while running or cursor < len(targets):
            while cursor < len(targets) and len(running) < workers:
                running[pool.submit(run, targets[cursor])] = cursor
                cursor += 1
            done, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in done:
                items[running.pop(future)] = future.result()
    return items


def execute(root, request):
    folder = game.data_root(root,request.get("branch","main"))/"assets"
    if folder.resolve()!=folder:
        raise B3DError("PERMISSION_DENIED","資產儲存目錄不可透過連結改指其他位置。")
    if request["operation"]=="game.asset.import" and not request.get("options",{}).get("idempotency_key"):
        raise B3DError("INVALID_ARGUMENT","匯入須指定 options.idempotency_key。")

    def run(target):
        try:
            result = one(root,folder,request,target)
            return dict(target=target,**result)
        except B3DError as exc:
            error = exc
        except sqlite3.Error as exc:
            error = B3DError("EXECUTION_FAILED","無法更新資產索引。",{"reason":str(exc)})
        except OSError as exc:
            error = B3DError("RESOURCE_EXHAUSTED" if exc.errno==28 else "EXECUTION_FAILED",
                             "無法存取或發布資產。",{"reason":str(exc)})
        except (ValueError,KeyError,IndexError,TypeError,OverflowError) as exc:
            error = B3DError("INVALID_ARGUMENT","資產內容不合法。",{"reason":str(exc)})
        return dict(target=target,error=dict(code=error.code,message=str(error),
                                            details=error.details,retryable=error.retryable))

    p = request["parameters"]
    compiling = request["operation"] == "game.asset.compile"
    targets = request["targets"]
    workers = min(len(targets), p.get("workers", 1)) if compiling else 1
    items = ordered_batch(targets, workers, run)
    result = {"items": items}
    failures = sum("error" in item for item in items)
    if compiling and ("workers" in p or "sources_by_world" in p):
        result["metrics"] = dict(workers=workers, succeeded=len(items)-failures, failed=failures)
    if failures:
        first = next(item["error"] for item in items if "error" in item)
        raise B3DError(first["code"] if failures==len(items) else "PARTIAL", first["message"],
                       result,first["retryable"])
    return result
