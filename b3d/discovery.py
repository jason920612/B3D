"""同一份指令描述供 CLI、協議驗證與能力查詢使用。"""

from dataclasses import dataclass, field
from difflib import get_close_matches
from pathlib import Path

from . import B3DError, __version__
from . import m3cli


@dataclass(frozen=True)
class Command:
    description: str
    usage: str
    result: tuple[str, ...]
    params: dict = field(default_factory=dict)
    required: tuple[str, ...] = ()
    target: str | None = None
    example_target: str | None = None
    writes: bool = False
    blender: bool = False


TEXT = {"type": "string", "minLength": 1}
BUILD_OPTIONS = {"async": {"type": "boolean"}, "atomic": {"type": "boolean"}, "idempotency_key": TEXT}
POSITIVE = {"type": "integer", "minimum": 1}
PAGE = {"limit": POSITIVE, "cursor": TEXT}
PAGED = {"task.list", "task.get", "inspect", "world.list", "sim.list", "engine.jobs"}
MULTI = {"inspect", "world.build"}
MULTI.update(name for name, item in m3cli.COMMANDS.items() if item.get("multi"))
OPTIONAL_SCENE = {"api.coverage", "api.describe"}
OPTIONAL_TARGET = OPTIONAL_SCENE | {"resource.inspect"}
OPTIONAL_TARGET.update(name for name, item in m3cli.COMMANDS.items() if item.get("optional_target"))
ROAD_REQUIREMENTS = {
    "mesh.road": ("extension", "mesh.b3d_road", "operator"),
    "geometry.road": ("release", "GeometryNodeB3DRoad", "rna"),
}
TASK = {"task_id": "task_01"}
DISCOVERY = {"help", "search", "schema", "examples", "capabilities"}
COMMANDS = {
    "help": Command("列出指令或查詢用法", "help world plan", ("operation", "usage"), {"topic": "world.plan"}),
    "schema": Command("查詢操作契約", "schema world build", ("parameters", "options"), {"topic": "world.build"}, ("topic",)),
    "examples": Command("取得 CLI 與協議範例", "examples world plan", ("cli", "request"), {"topic": "world.plan"}),
    "search": Command("依名稱與說明搜尋操作及工作空間工具", "search 城市", ("operations", "tools"), {"query": "城市"}, ("query",)),
    "capabilities": Command("查詢本機可用功能、工具與限制，--scene 可依一般場景的引擎鎖判斷", "capabilities", ("operations", "engine", "tools")),
    "engine.list": Command("探測本機 Blender 及工作空間註冊的建置與通道", "engine list", ("items",)),
    "workspace.init": Command("建立工作空間，路徑預設為目前目錄", "workspace init demo --path ./demo",
                              ("name",), {"name": "demo", "path": "./demo"}, ("name",), writes=True),
    "world.list": Command("列出已發布的世界", "world list", ("items", "next_cursor")),
    "world.plan": Command("規劃城市建置，可重複 --set。首次須提供 --file，不改變已發布世界",
                          "world plan city --file examples/city/world.json --set population=1200",
                          ("plan_id", "base_revision", "affected", "pending", "conflicts", "summary"),
                          {"file": "examples/city/world.json", "set": {"population": 1200}},
                          target="world", example_target="city", writes=True),
    "world.build": Command("依計畫建置。多目標請依序重複 --target 及 --plan-id，--atomic 要求整批提交",
                           "world build city --plan-id plan_01 --async --idempotency-key build-01",
                           ("task_id", "status"), {"plan_id": "plan_01"}, ("plan_id",),
                           "world", "city", writes=True, blender=True),
    "inspect": Command("查詢版本、建築、覆寫與產物。重複 --target 或以 '*' 選取全部世界，用 --limit、--cursor 分頁", "inspect --target city",
                       ("world_id", "revision", "summary", "items", "overrides", "artifacts"),
                       target="world", example_target="city"),
    "view.capture": Command("重開原生場景拍攝預覽，預設 perspective",
                            "view capture --scene city_main --angle top",
                            ("artifact_id", "scene_id", "revision", "path", "angle"),
                            {"angle": "top"}, target="scene", example_target="city_main", writes=True, blender=True),
    "task.list": Command("列出持久任務，可用 --limit、--cursor 分頁", "task list", ("items", "next_cursor")),
    "task.get": Command("讀取任務狀態與產物，可用 --limit、--cursor 查詢批次步驟", "task get task_01", ("task_id", "status", "items", "next_cursor"), TASK, ("task_id",)),
    "task.cancel": Command("請求取消任務", "task cancel task_01", ("task_id", "status"), TASK, ("task_id",), writes=True),
    "task.retry": Command("重試失敗任務", "task retry task_01", ("task_id", "status"), TASK, ("task_id",),
                          writes=True, blender=True),
}

SCENE = {"target": "scene", "example_target": "city_main"}
ASSET = {"target": "asset", "example_target": "paint"}
LOT = "city/west/homes/lot-02"
STEP = {"id": "a", "operation": "world.build", "targets": ["city"], "parameters": {"plan_id": "plan_01"}}
COMMANDS.update({
    "collab.status": Command("查看共同編輯快照、未解衝突及歷史", "collab status --scene city_main",
                             ("revision", "world_revision", "fields", "conflicts", "history"), **SCENE),
    "collab.edit": Command("從共同版本提交單一欄位，--actor 是操作者標籤",
                           f"collab edit --scene city_main --actor alice --object {LOT} --field facade --value blue --base-revision rev_01",
                           ("revision", "edit_id"), {"actor": "alice", "object": LOT, "field": "facade", "value": "blue"},
                           ("actor", "object", "field", "value"), **SCENE, writes=True),
    "collab.resolve": Command("選擇現有或候選修改以解決衝突",
                              "collab resolve --scene city_main --actor alice --conflict-id conflict_01 --choice proposed",
                              ("revision", "edit_id"), {"actor": "alice", "conflict_id": "conflict_01", "choice": "proposed"},
                              ("actor", "conflict_id", "choice"), **SCENE, writes=True),
    "collab.undo": Command("局部撤回指定欄位的修改",
                           "collab undo --scene city_main --actor alice --edit-id edit_01",
                           ("revision", "edit_id"), {"actor": "alice", "edit_id": "edit_01"},
                           ("actor", "edit_id"), **SCENE, writes=True),
    "collab.open": Command("開啟 Blender GUI 協作工作階段", "collab open --scene city_main --actor alice",
                           ("pid", "session_id", "blend"), {"actor": "alice"}, ("actor",), **SCENE, writes=True, blender=True),
    "collab.export": Command("將協作結果另存為原生檔", "collab export --scene city_main",
                             ("blend", "revision"), **SCENE, writes=True, blender=True),
    "batch.run": Command("跨世界批次建置。檔案為含 steps 的物件，也可直接用 --steps 傳 JSON 陣列",
                         "batch run --file jobs.json --async --atomic", ("task_id", "status", "counts", "items", "next_cursor"),
                         {"steps": [STEP]}, ("steps",), writes=True, blender=True),
    "resource.list": Command("列出可用計算資源", "resource list", ("items",)),
    "resource.inspect": Command("檢視本機派送預算、用量及限制", "resource inspect",
                                ("slots", "reason", "active", "available_slots"), target="host"),
    "resource.configure": Command("設定工作空間並行槽位、記憶體與 CPU 預算",
                                  "resource configure --slots 2 --ram-mb 8192 --cpu-threads 4",
                                  ("slots", "reason", "active", "available_slots"),
                                  {"slots": 2, "ram_mb": 8192, "cpu_threads": 4}, writes=True),
    "asset.list": Command("列出工作空間的共用資產", "asset list", ("items",)),
    "asset.inspect": Command("檢查資產版本和場景引用", "asset inspect paint", ("items", "bindings", "revision"), **ASSET),
})
for action, description in (("export", "攜出工作空間至指定目錄"), ("import", "從指定目錄匯入至新的工作空間")):
    COMMANDS[f"workspace.{action}"] = Command(description, f"workspace {action} --path ./package",
        ("missing", "affected_worlds", "workspace_id", "revision", "path", "assets"),
        {"path": "./package"}, ("path",), writes=True)
for action, description in (("create", "建立共用材質"), ("update", "新增材質版本")):
    COMMANDS[f"asset.{action}"] = Command(description, f"asset {action} paint --color '#239be3'",
        ("asset_id", "version", "color", "revision"), {"color": "#239be3"}, ("color",), **ASSET, writes=True)
for action, description, extra, params in (
    ("link", "將建築連至固定或追蹤材質", " --mode tracking", {"mode": "tracking"}),
    ("unlink", "解除個別建築的材質引用", "", {}),
    ("override", "覆寫個別實例顏色，以 inherit 清除", " --color '#9f4412'", {"color": "#9f4412"}),
    ("sync", "同步追蹤引用", "", {}),
):
    COMMANDS[f"asset.{action}"] = Command(description, f"asset {action} paint --object-id {LOT}{extra}",
        ("world_id", "revision", "world_revision", "bindings", "artifacts"),
        {"object_id": LOT, **params}, ("object_id", "color") if action == "override" else ("object_id",),
        **ASSET, writes=True, blender=True)

for _op, _item in m3cli.COMMANDS.items():
    if _op in COMMANDS:
        raise ValueError(f"已存在指令 {_op}")
    _target = "scene" if _op in OPTIONAL_SCENE else _item.get("target")
    COMMANDS[_op] = Command(
        _item["description"], m3cli.usage(_op, _item), tuple(_item.get("result", ())),
        _item.get("params", {}), tuple(_item.get("required", ())), _target,
        _item.get("example_target", "Studio") if _target and _op not in OPTIONAL_SCENE else None,
        _item.get("writes", False), _item.get("blender", False),
    )
GROUPS = {name.split(".")[0] for name in COMMANDS if "." in name}
SUBGROUPS = {".".join(name.split(".")[:n]) for name in COMMANDS for n in range(2, name.count(".") + 1)}
BASE_OPERATIONS = {"world.plan", "world.build", "collab.edit", "workspace.export"} | {
    op for op, spec in COMMANDS.items() if op.startswith("asset.") and spec.writes
}
ANGLES = {"enum": ["perspective", "front", "top"], "default": "perspective"}
COLOR = {"type": "string", "pattern": "^#[0-9A-Fa-f]{6}$"}


def command(op):
    if op not in COMMANDS:
        raise B3DError("INVALID_ARGUMENT", f"未知操作 {op}", {
            "suggestions": get_close_matches(op, COMMANDS), "help": "b3d help",
        })
    return COMMANDS[op]


def object_schema(props, required=()):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


def describe(op):
    cmd = command(op)
    props = dict.fromkeys(cmd.params, TEXT)
    options = PAGE if op in PAGED else {}
    required = cmd.required
    if op in m3cli.COMMANDS:
        props = m3cli.parameters(op)
        options = m3cli.COMMANDS[op].get("options", options)
    elif op == "world.plan":
        props["set"] = object_schema({
            "population": {"type": "integer", "minimum": 0, "description": "人，上限依世界定義及分區容量決定"},
            "sun_angle": {"type": "number", "minimum": 0, "maximum": 90, "description": "度"},
        })
        props["set"]["additionalProperties"] = {
            "type": "number", "description": "自訂工具使用的數值參數，名稱、型別及範圍須符合世界定義。"
        }
    elif op == "world.build":
        props["plan_ids"] = {"type": "array", "minItems": 1, "items": TEXT, "description": "與 targets 依序一一配對"}
        required = ()
        options = BUILD_OPTIONS
    elif op == "view.capture":
        props["angle"] = ANGLES
    elif op == "batch.run":
        step = object_schema({
            "id": TEXT, "operation": {"enum": ["world.build", "view.capture"]},
            "targets": {"type": "array", "minItems": 1, "maxItems": 1, "items": TEXT},
            "parameters": object_schema({"plan_id": TEXT, "angle": ANGLES}),
            "after": {"type": "array", "items": TEXT, "uniqueItems": True},
        }, ("id", "operation", "targets", "parameters"))
        props["steps"] = {"type": "array", "minItems": 1, "items": step,
                          "description": "每個 world.build 使用一個 plan_id。view.capture 的 after 必須列出該世界的建置步驟。"}
        options = BUILD_OPTIONS
    elif op == "resource.configure":
        props = dict.fromkeys(props, POSITIVE)
    elif op == "collab.edit":
        props["field"] = {"enum": ["scale", "facade", "ortho_scale"]}
        props["value"] = {"type": ["number", "string"],
                          "description": "外牆為 blue、brick 或 #RRGGBB。倍率為 0.001 至 1000。"}
    elif op == "collab.resolve":
        props["choice"] = {"enum": ["current", "proposed"]}
    elif op == "asset.link":
        props.update(mode={"enum": ["tracking", "fixed"]}, version=TEXT)
    elif op in ("asset.create", "asset.update", "asset.override"):
        props["color"] = COLOR if op != "asset.override" else {"type": "string", "pattern": "^(#[0-9A-Fa-f]{6}|inherit)$"}
    elif op == "capabilities":
        props = {"engine": {**TEXT, "description": "可指定 official、工作空間通道或建置識別"},
                 "scene": {**TEXT, "description": "依指定一般場景的引擎版本查詢，不可與 engine 混用"},
                 "mode": {"enum": ["headless", "gui"]}}
    if op.startswith("asset.") and cmd.writes:
        props["actor"] = TEXT
    params = object_schema(props, required)
    params.update(m3cli.COMMANDS.get(op, {}).get("constraints", {}))
    if op == "world.build":
        params["oneOf"] = [{"required": ["plan_id"]}, {"required": ["plan_ids"]}]
    if op == "game.runtime.create":
        params["oneOf"] = [{"required": ["fixture"]}, {"required": ["artifact_id"]}]
    if op == "game.runtime.step":
        params["if"] = {"required": ["catchup_budget"]}
        params["then"] = {"required": ["realtime"], "properties": {"realtime": {"const": True}}}
    if op == "game.replay.verify":
        params["if"] = {"properties": {"mode": {"const": "tolerance"}}, "required": ["mode"]}
        params["then"] = {"required": ["abs_tol", "rel_tol"]}
    outputs = {key: {"type": "string"} for key in cmd.result}
    for key in ("operations", "tools", "affected", "pending", "conflicts", "items", "overrides", "history",
                "bindings", "missing", "affected_worlds", "assets"):
        if key in outputs:
            outputs[key] = {"type": "array"}
    for key in ("engine", "summary", "artifacts", "parameters", "options", "request", "counts", "fields"):
        if key in outputs:
            outputs[key] = {"type": "object"}
    if "next_cursor" in outputs:
        outputs["next_cursor"] = {"type": ["string", "null"]}
    if "reason" in outputs:
        outputs["reason"] = {"type": ["string", "null"]}
    for key in ("pid", "slots", "active", "available_slots"):
        if key in outputs:
            outputs[key] = {"type": "integer"}
    base = "required" if op == "collab.edit" else "optional" if op in BASE_OPERATIONS else "forbidden"
    if op in m3cli.COMMANDS:
        entry = m3cli.COMMANDS[op]
        accepts_base = cmd.writes and op not in {"sim.run", "tool.create"}
        base = entry.get("base_revision", "optional" if accepts_base else "forbidden")
        # M3 results vary by operation. Unspecified fields are intentionally untyped.
        outputs = {key: {} for key in cmd.result}
        outputs.update(entry.get("result_schema", {}))
    count = ("0+" if op in OPTIONAL_TARGET else "1+") if op in MULTI else (
        "0-1" if op in OPTIONAL_TARGET else int(bool(cmd.target)))
    return {
        "operation": op, "description": cmd.description, "usage": f"b3d {cmd.usage} --json",
        "workspace": ("裝置探測不需要工作空間。" if op == "game.render.probe" else
                      "以 --workspace 指定既有工作空間。遊戲實例及 game_ 任務依 --branch 分隔，預設 main。"
                      if op.startswith("game.") or op in {"task.get", "task.cancel", "task.retry"}
                      else "以 --workspace 指定路徑，預設目前目錄。僅支援 main 分支。"),
        "target": {"kind": cmd.target, "count": count},
        "base_revision": base,
        "parameters": params,
        "options": object_schema(options),
        "result": {"type": "object", "properties": outputs},
        "writes": cmd.writes, "requires_blender": cmd.blender,
    }


def example(op):
    cmd = command(op)
    req = {"protocol": "1.0", "request_id": "example", "operation": op, "parameters": cmd.params}
    if cmd.example_target:
        req["targets"] = [cmd.example_target]
    if op == "world.build":
        req["options"] = {"async": True, "idempotency_key": "build-01"}
    if op == "batch.run":
        req["options"] = {"async": True, "atomic": True}
    if describe(op)["base_revision"] == "required":
        req["base_revision"] = "rev_01"
    return {"cli": describe(op)["usage"], "request": req, "result_fields": list(cmd.result)}


def discover(req):
    op = req["operation"]
    p = req["parameters"]
    topic = p.get("topic", "")
    if op == "schema" or (op == "help" and topic in COMMANDS):
        spec = describe(topic)
        if op == "schema" and topic.startswith("game."):
            from .game import capabilities
            spec["runtime"] = capabilities(topic)
        return spec
    if op == "examples":
        return example(topic) if topic else {"examples": [example(name) for name in COMMANDS]}
    match = p.get("query", "").casefold()
    items = [
        {"operation": name, "description": cmd.description, "usage": f"b3d {cmd.usage}", "requires_blender": cmd.blender}
        for name, cmd in COMMANDS.items()
        if (not topic or name.startswith(topic + ".")) and match in f"{name} {cmd.description} {cmd.usage}".casefold()
    ]
    if topic and not items:
        command(topic)
    result = {"version": __version__, "operations": items}
    if op == "help":
        result.update(workspace=str(Path(req.get("workspace", ".")).resolve()),
                      transport="b3d execute (--file request.json | --stdin | --stream) --json",
                      flags="--workspace PATH   --json   --branch main   --base-revision ID")
    else:
        from . import engine as adapter
        from .tool_registry import search
        root = Path(req.get("workspace", ".")).expanduser().resolve()
        if "scene" in p:
            from .studio import inspect
            scene = inspect(root, p["scene"])
            expected = scene.get("source", {}).get("engine", {})
            if not expected.get("build_id"):
                raise B3DError("MISSING_DEPENDENCY", "場景缺少已鎖定的引擎版本。")
            with adapter.workspace(root):
                engine = adapter._require(expected)
            result.update(scene_id=scene["scene_id"], scene_revision=scene["scene_revision"])
        elif "engine" in p:
            from .forge_channel import resolve
            engine = resolve(root, p["engine"])
        else:
            with adapter.workspace(root):
                engine = adapter.probe()
        try:
            catalog = search(root, match)
        except B3DError as exc:
            if exc.code != "NOT_FOUND":
                raise
            result["tools"] = []
        else:
            result.update(tools=catalog["items"], tools_revision=catalog["revision"])
        result.update(engine=engine, mode=p.get("mode", "headless"), protocol="1.0",
                      multi_target_operations=sorted(MULTI), max_targets_per_request=None)
        game_hosts = {}
        if any(item["operation"].startswith("game.") for item in items):
            from .game import capabilities, runtime_binary
            result["game"] = capabilities()
            game_hosts[runtime_binary()] = result["game"]
        for item in items:
            item["requires_gui"] = item["operation"] in ("collab.open", "game.render.window")
            item["available"] = not item["requires_blender"] or engine["available"]
            if item["operation"].startswith("game."):
                host = runtime_binary(item["operation"])
                if host not in game_hosts:
                    game_hosts[host] = capabilities(item["operation"])
                item["available"] = game_hosts[host]["available"]
                if not item["available"]:
                    item["reason"] = game_hosts[host]["reason"]
                elif item["requires_gui"] and result["mode"] == "headless":
                    item.update(available=False, reason="開啟遊戲視窗需要桌面。")
                continue
            if item["operation"] in ROAD_REQUIREMENTS:
                profile, identifier, kind = ROAD_REQUIREMENTS[item["operation"]]
                item["requires_native"] = identifier
                item["availability_scope"] = "scene" if "scene" in p else "engine"
                item["check"] = {"operation": "api.coverage", "parameters": {"kind": kind, "query": identifier}}
                if "scene" in p:
                    item["check"]["targets"] = [p["scene"]]
                item["hint"] = "實際操作依場景的引擎鎖決定。用 api coverage --scene 場景名稱 --query " + identifier + " 實查。"
                if engine.get("profile") != profile or (profile == "release" and engine.get("required_suite") != "city-node"):
                    item.update(available=False, reason=f"此建置未宣告 {identifier}，需包含該能力的 {profile} 引擎。")
                    continue
            if not item["available"]:
                item["reason"] = "找不到 Blender，請檢查 B3D_BLENDER 和 engine list。"
            elif item["requires_gui"] and p.get("mode") == "headless":
                item.update(available=False, reason="開啟協作工作階段需要 Blender GUI。")
    return result
