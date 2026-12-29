"""本機工作空間的操作路由、場景編輯及世界建置協調。"""

from contextlib import closing
import base64
import hashlib
import json
import math
from pathlib import Path
import struct
from uuid import uuid4

from . import B3DError, engine, store, tasks


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"重複的欄位 {key}")
        result[key] = value
    return result


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"不支援的數值 {text}")
    return value


def _read_source(path):
    try:
        with Path(path).expanduser().open(encoding="utf-8-sig") as stream:
            return json.load(stream, object_pairs_hook=_unique, parse_float=_number,
                             parse_constant=_number)
    except FileNotFoundError as exc:
        raise B3DError("NOT_FOUND", "找不到世界定義檔。", {"file": path}) from exc
    except PermissionError as exc:
        raise B3DError("PERMISSION_DENIED", "無法讀取世界定義檔。", {"file": path}) from exc
    except (ValueError, OSError, RecursionError) as exc:
        raise B3DError("INVALID_ARGUMENT", "無法解析世界定義檔。",
                       {"file": path, "reason": str(exc)}) from exc


def _require_base(request, actual):
    if "base_revision" in request and request["base_revision"] != actual:
        raise B3DError("REVISION_CONFLICT", "指定的基準版本不符。",
                       {"expected": request["base_revision"], "actual": actual})


def _snapshot(root, target):
    # 同一快照讀取分支頭與舊世界。求值期間不長時間持有讀取交易。
    with closing(store.connect(root)) as db:
        db.execute("BEGIN")
        return store.head(db), store.world(db, target)


def _world_plan(root, target, request):
    from .assets import snapshot
    from .city import evaluate

    params = request["parameters"]
    with closing(store.connect(root)) as db:
        db.execute("BEGIN")
        base, previous = store.head(db), store.world(db, target)
        _require_base(request, base)
        bindings = snapshot(db, target)

    if "file" in params:
        source = _read_source(params["file"])
    elif previous:
        source = previous["source"]
    else:
        raise B3DError("NOT_FOUND", "首次規劃請以 --file 指定世界定義。",
                       {"world_id": target})
    if not isinstance(source, dict) or source.get("id") != target:
        raise B3DError("INVALID_ARGUMENT", "世界定義的 id 必須與目標相同。",
                       {"world_id": target})
    definitions = source.get("parameters")
    if not isinstance(definitions, dict) or not isinstance(params.get("set", {}), dict):
        raise B3DError("INVALID_ARGUMENT", "parameters 與 set 必須是物件。")
    for key, value in params.get("set", {}).items():
        if not isinstance(definitions.get(key), dict) or "value" not in definitions[key]:
            raise B3DError("INVALID_ARGUMENT", "找不到指定的世界參數。", {"parameter": key})
        definitions[key]["value"] = value

    prior = previous["model"] if previous else None
    if "world_tools" in source or (prior and prior.get("world_tools")):
        from . import world_tool
        model = world_tool.evaluate(root, source, prior)
    else:
        model = evaluate(source, prior)
    model["engine"] = engine.probe()
    model["bindings"] = bindings
    present = {item["id"] for item in model["buildings"]}
    for binding in bindings:
        if binding["target"] not in present:
            model["conflicts"].append({"target": binding["target"],
                                       "reason": "asset_target_missing", "binding": binding})
    metadata = {
        "plan_id": f"plan_{uuid4().hex}",
        "world_id": target,
        "base_revision": base,
        "world_revision": previous["world_revision"] if previous else None,
    }
    # 只保存已解析的資料。建置不再讀取原始路徑，且發布時會重驗世界基準。
    with closing(store.connect(root)) as db:
        store.save_plan(db, {**metadata, "source": source, "model": model})
    fields = ("summary", "affected", "conflicts", "changes", "cache", "lock", "engine", "bindings")
    return {**metadata, "pending": [], "estimated_cost": None,
            **{key: model[key] for key in fields if key in model}}


def _build(root, target, request):
    plan_id = request["parameters"]["plan_id"]
    with closing(store.connect(root)) as db:
        plan = store.plan(db, plan_id)
    if plan["world_id"] != target:
        raise B3DError("INVALID_ARGUMENT", "該計畫不屬於指定世界。",
                       {"plan_id": plan_id, "world_id": target})
    _require_base(request, plan["base_revision"])
    if plan["model"]["conflicts"]:
        raise B3DError("REVISION_CONFLICT", "請先處理覆寫衝突並重新規劃。",
                       {"plan_id": plan_id, "conflicts": plan["model"]["conflicts"]})
    # 已成功的冪等請求即使世界已前進仍可查回。任務層先查重再核對目前版本。
    return tasks.submit(root, plan_id, request.get("options", {}))


def _summary(world):
    return {key: world[key] for key in
            ("world_id", "scene_id", "world_revision", "revision", "summary", "artifacts")}


def _inspect(world, revision):
    model, source = world["model"], world["source"]
    return {
        **_summary(world),
        # revision 可直接作下次規劃的基準，source_revision 指向產物發布點。
        "revision": revision, "source_revision": world["revision"],
        "parameters": {k: v["value"] for k, v in source["parameters"].items()},
        "overrides": source["overrides"], "assets": source["assets"],
        "bindings": model.get("bindings", []),
        "buildings": model["buildings"], "items": model["buildings"], "next_cursor": None,
        **{k: model[k] for k in ("tiles", "changes", "cache", "engine", "lock") if k in model},
    }


def _multi_build(root, request):
    from . import batch
    targets, params = request.get("targets", []), request["parameters"]
    ids = params.get("plan_ids")
    if not targets or not isinstance(ids, list) or len(ids) != len(targets) or "plan_id" in params:
        raise B3DError("INVALID_ARGUMENT", "每個世界需要一個相對應的計畫 ID。")
    if len(set(targets)) != len(targets):
        raise B3DError("INVALID_ARGUMENT", "世界目標不可重複。")
    # 只讀取明示基準所需欄位，完整計畫由批次受理交易驗證，避免雙重解碼整批世界。
    if "base_revision" in request:
        with closing(store.connect(root)) as db:
            for row in db.execute("""SELECT p.base_revision FROM json_each(?) i
                                     JOIN plans p ON p.plan_id=i.value""", (json.dumps(ids),)):
                _require_base(request, row[0])
    steps = [{"id": f"s{n}", "operation": "world.build", "targets": [world_id],
              "parameters": {"plan_id": plan_id}}
             for n, (world_id, plan_id) in enumerate(zip(targets, ids), 1)]
    req = {k: v for k, v in request.items() if k not in ("targets", "base_revision")}
    return batch.dispatch(root, {**req, "operation": "batch.run", "parameters": {"steps": steps}})


def _layers(db, revision, items, detailed):
    states = store.scene_layers(db, revision, [w["scene_id"] for w in items])
    for item in items:
        state = states[item["scene_id"]]
        fields = state["fields"]
        item["artifact_layer"] = "base"
        item["layer"] = "collaboration" if fields else "base"
        item["collaboration"] = {
            "last_edit_revision": state["last_edit_revision"],
            "pending_conflicts": state["pending_conflicts"],
            "override_count": sum(map(len, fields.values())),
            "status_operation": "collab.status", "export_operation": "collab.export",
            "capture_operation": "view.capture", "targets": [item["scene_id"]],
        }
        if detailed:
            item["collaboration"]["fields"] = fields


def _read_page(root, request):
    """分頁沿用第一頁的分支版本。游標只適用相同操作和選取。"""
    op, targets = request["operation"], request.get("targets", [])
    options = request.get("options", {})
    limit = options.get("limit", 100)
    if type(limit) is not int or not (0 < limit < 2**63 - 1):
        raise B3DError("INVALID_ARGUMENT", "分頁大小必須為正整數。")
    if op == "inspect" and not targets:
        raise B3DError("INVALID_ARGUMENT", "至少指定一個世界 ID。")
    selector = hashlib.sha256(json.dumps([op, targets]).encode()).hexdigest()
    with closing(store.connect(root)) as db:
        db.execute("BEGIN")
        revision, offset = store.head(db), 0
        if "cursor" in options:
            try:
                raw = base64.b64decode(options["cursor"], altchars=b"-_", validate=True)
                revision, offset, key = json.loads(raw)
                if (not isinstance(revision, str) or key != selector or type(offset) is not int
                        or not 0 <= offset < 2**63):
                    raise ValueError
            except (ValueError, TypeError, RecursionError) as exc:
                raise B3DError("INVALID_ARGUMENT", "無效的查詢游標。") from exc
        single = op == "inspect" and len(targets) == 1 and targets != ["*"]
        result = {"revision": revision}
        if single:
            world = store.read_worlds(db, revision, targets, 0, 1)[0]
            result = _inspect(world, revision)
            _layers(db, revision, [result], True)
            page = result["buildings"][offset:offset + limit + 1]
            result["buildings"] = page[:limit]
        else:
            rows = store.read_worlds(db, revision, [] if targets == ["*"] else targets,
                                     offset, limit + 1, summary_only=op == "world.list")
            if targets == ["*"] and not rows:
                raise B3DError("EMPTY_TARGET", "沒有符合條件的世界。")
            page = rows if op == "world.list" else [_inspect(w, revision) for w in rows]
            _layers(db, revision, page[:limit], op == "inspect")
    cursor = None
    if len(page) > limit:
        raw = json.dumps([revision, offset + limit, selector]).encode()
        cursor = base64.urlsafe_b64encode(raw).decode()
    return {**result, "items": page[:limit], "next_cursor": cursor}


def _capture(root, world, angle):
    from . import collab
    if angle not in ("front", "top", "perspective"):
        raise B3DError("INVALID_ARGUMENT", "不支援的視角。", {"angle": angle})
    merged = collab.capture(root, world, angle)
    if merged is not None:
        return merged
    image_id = f"image_{uuid4().hex}"
    output = root / ".b3d" / "captures" / f"{image_id}.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    engine.capture(Path(world["artifacts"]["blend"]), output, angle,
                   expected=world["artifacts"].get("engine", world["model"]["engine"]))
    with output.open("rb") as stream:
        header = stream.read(24)
    if len(header) < 24 or not header.startswith(b"\x89PNG\r\n\x1a\n"):
        raise B3DError("EXECUTION_FAILED", "引擎未傳回 PNG 圖片。")
    width, height = struct.unpack(">II", header[16:24])
    return {"scene_id": world["scene_id"], "artifact_id": image_id, "layer": "base",
            "source_revision": world["revision"],
            "revision": world["revision"], "angle": angle, "path": str(output),
            "format": "png", "width": width, "height": height}


def dispatch(request: dict) -> dict:
    """執行 CLI 已驗證的操作，回傳未封裝的結果。"""
    root = Path(request.get("workspace", ".")).expanduser().resolve()
    with engine.workspace(root):
        return _dispatch(root, request)


def _dispatch(root: Path, request: dict) -> dict:
    op, params = request["operation"], request["parameters"]
    if op.startswith("game."):
        from . import game
        return game.dispatch(root, request)
    if op in {"task.get", "task.cancel", "task.retry"} and params["task_id"].startswith("game_"):
        from . import game_jobs
        return game_jobs.dispatch(root, request)
    if request.get("branch", "main") != "main":
        raise B3DError("CAPABILITY_UNAVAILABLE", "目前只支援 main 分支。")
    if op in {"engine.source", "engine.fork"}:
        from . import forge_source
        return forge_source.dispatch(root, request)
    if op in {"engine.build", "engine.test", "engine.compare", "engine.jobs"} or (
            op in {"task.get", "task.retry", "task.cancel"} and params["task_id"].startswith("forge_")):
        from . import forge_jobs
        return forge_jobs.dispatch(root, request)
    if op in {"engine.list", "engine.inspect", "engine.history", "engine.promote", "engine.rollback"}:
        from . import forge_channel
        return forge_channel.dispatch(root, request)
    if op == "workspace.init":
        path = params.get("path", request.get("workspace", "."))
        return store.init(Path(path).expanduser().resolve(), params["name"])
    # 登錄檔標示負責的模組。程式碼只能從本機固定入口載入。
    from .m3cli import PROVIDERS
    provider = PROVIDERS.get(op)
    if provider == "m5cli":
        from . import m5cli
        return m5cli.dispatch(root, request)
    if provider == "engine_install":
        from . import engine_install
        return engine_install.dispatch(root, request)
    if provider == "migration":
        from . import migration
        return migration.dispatch(root, request)
    if provider == "studio":
        from . import studio
        return studio.dispatch(root, request)
    if provider in ("native", "creative"):
        from . import native
        return native.dispatch(root, request)
    if provider in ("tool", "workflow"):
        from . import tools
        return tools.dispatch(root, request)
    if provider == "sim":
        from . import sim
        return sim.dispatch(root, request)
    if op.startswith("collab."):
        from . import collab
        return collab.dispatch(root, request)
    if op.startswith(("batch.", "resource.")):
        from . import batch
        return batch.dispatch(root, request)
    if op.startswith("asset.") or op in ("workspace.export", "workspace.import"):
        from . import assets
        return assets.dispatch(root, request)
    options = request.get("options") or {}
    if op == "task.list":
        return tasks.list_tasks(root, options) if options else tasks.list_tasks(root)
    if op == "task.get" and options:
        return tasks.get(root, params["task_id"], options)
    if op in ("task.get", "task.cancel", "task.retry"):
        actions = {"task.get": tasks.get, "task.cancel": tasks.cancel, "task.retry": tasks.retry}
        return actions[op](root, params["task_id"])
    if op in ("world.list", "inspect"):
        return _read_page(root, request)
    if op == "world.build" and ("plan_ids" in params or len(request.get("targets", [])) > 1):
        return _multi_build(root, request)
    if op not in ("world.plan", "world.build", "view.capture"):
        raise B3DError("CAPABILITY_UNAVAILABLE", "目前不支援此操作。", {"operation": op})
    if len(request.get("targets", [])) != 1:
        raise B3DError("INVALID_ARGUMENT", "本操作需要一個確切目標。")
    target = request["targets"][0]
    if op == "world.plan":
        return _world_plan(root, target, request)
    if op == "world.build":
        return _build(root, target, request)
    # 舊有城市場景 ID 固定以 _main 結尾，studio 建立通用場景時保留此後綴。
    if not target.endswith("_main"):
        from . import native
        return native.dispatch(root, request)
    _, world = _snapshot(root, target.removesuffix("_main"))
    if world is None or world["scene_id"] != target:
        raise B3DError("NOT_FOUND", "找不到已發布的目標。", {"target": target})
    return _capture(root, world, params.get("angle", "perspective"))
