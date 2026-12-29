"""M8 CLI。創作側可獨立使用，verify 由獨立遊戲載入器執行。"""
from . import B3DError
from .game_commands import native_operation, TEXT, UINT, POS, FLAG, WORKERS, record


def assets(root, request):
    from .m8_assets import execute
    return execute(root, request)


def editing(root, request):
    from .m8_sync import execute
    return execute(root, request)


def validate_compile(request):
    p = request["parameters"]
    if ("sources" in p) == ("sources_by_world" in p):
        raise B3DError("INVALID_ARGUMENT", "請在共用 sources 和逐世界 sources_by_world 之間擇一。")
    if "sources_by_world" in p:
        keys = p["sources_by_world"].keys()
        targets = set(request["targets"])
        if keys != targets:
            raise B3DError("INVALID_ARGUMENT", "sources_by_world 必須逐一對應所有目標世界。",
                           {"missing": sorted(targets - keys), "unknown": sorted(keys - targets)})


def command(label, schema, params, required=(), *, target="scene", handler=assets, writes=True,
            constraints=None, validate_request=None):
    return native_operation(label, schema, params, required, target=target, handler=handler,
                            constraints=constraints, validate_request=validate_request,
                            multi=True, writes=writes, persistent=writes,
                            runtime="python" if handler else "game",
                            result={"items": {"type": "array", "items": {"type": "object"}}, "metrics": OBJECT})


OBJECT = {"type": "object"}
NAMES = {"type": "array", "items": TEXT, "minItems": 1, "uniqueItems": True}
FORMAT = {"enum": ["blend", "gltf", "glb", "usd", "usda", "usdc"]}
ACCESS = {"scene": TEXT, "frame": {"type": "integer"}, "collection": TEXT, "view_layer": TEXT,
          "blender": TEXT, "build_id": TEXT, "allow_loss": FLAG, "allow_bake": FLAG,
          "target_build_id": TEXT, "target_blender": TEXT}
SOURCE = record({"asset_id": TEXT, "revision": TEXT, "transform": {
    "type": "array", "items": {"type": "number"}, "minItems": 16, "maxItems": 16}},
    ("asset_id", "revision"))
SOURCES = {"type": "array", "items": SOURCE, "minItems": 1}
CHANGES = {"type": "array", "items": record({"entity_id": TEXT, "field": TEXT, "value": {}},
                                             ("entity_id", "field", "value"))}
COMMANDS = {
    "game.asset.import": command("從隔離副本擷取固定來源、依賴圖及永久識別",
        {**ACCESS, "format": FORMAT, "path": TEXT, "dependency_root": TEXT, "pairing": OBJECT,
         "variants": OBJECT, "collab_scene": TEXT, "collab_revision": TEXT, "authorized": FLAG,
         "studio_scene": TEXT, "studio_revision": TEXT, "portable": FLAG,
         "parent_revision": TEXT}, {"format": "blend", "path": "lighthouse.blend"}, ("format",)),
    "game.asset.inspect": command("查詢固定資產的來源、相依與反向引用",
        {"revision": TEXT, "limit": POS, "offset": UINT, "include_asset": FLAG}, {}, writes=False),
    "game.asset.export": command("反向匯出指定版本到新目的地，列明轉換損失",
        {**ACCESS, "revision": TEXT, "path": TEXT, "format": FORMAT},
        {"revision": "0"*64, "path": "copy.glb", "format": "glb"},
        ("revision", "path", "format")),
    "game.asset.compile": command("以共用 sources 或逐世界 sources_by_world 編譯固定來源，依目標順序回報",
        {"sources": {**SOURCES, "description": "全體世界共用的固定來源。"},
         "sources_by_world": {"type": "object", "additionalProperties": SOURCES, "minProperties": 1,
                              "description": "鍵須恰好對應 targets，每個世界指定自己的來源陣列。"},
         "workers": {**WORKERS, "default": 1, "description": "同時編譯的世界數上限。"},
         "platform": {"enum": ["windows-x64"]}, "quality": {"enum": ["full", "base"]},
         "estimate": FLAG, "private": FLAG, "release": FLAG, "portable": FLAG,
         "storage_bytes": POS, "package_path": TEXT,
         "proxies": {"type":"array","items":record({"entity_id":TEXT, "shape":{"enum":["box","mesh"]}},
                                                 ("entity_id","shape"))}},
        {"sources":[{"asset_id":"lighthouse","revision":"0"*64}]}, target="world",
        constraints={"oneOf": [{"required": ["sources"]}, {"required": ["sources_by_world"]}]},
        validate_request=validate_compile),
    "game.asset.verify": command("以原生載入器回讀平台包，核對世界及全部摘要",
        {"manifest_digest":TEXT}, {"manifest_digest":"0"*64}, ("manifest_digest",),
        target="world", handler=None, writes=False),
    "game.blender.attach": command("建立場景工作副本與連線",
        {"mode":{"enum":["interactive","background"]},"actor":TEXT}, {"mode":"background"}, handler=editing),
    "game.blender.detach": command("中斷連線並保留未提交提案",
        {"connection_id":TEXT}, {"connection_id":"session-a"}, ("connection_id",), handler=editing),
    "game.edit.sync": command("拉取、提出修改或按版本提交",
        {"action":{"enum":["pull","propose","commit"]}, "connection_id":TEXT, "cursor":UINT,
         "changes":CHANGES, "proposal_id":TEXT, "actor":TEXT, "sequence":UINT, "undo":TEXT, "busy":FLAG},
        {"action":"pull"}, ("action",), handler=editing),
    "game.edit.resolve": command("基於已閱版本重驗衝突，產生新提案",
        {"conflict_id":TEXT, "reviewed_revision":TEXT, "choice":{"enum":["current","proposed","manual"]},
         "changes":CHANGES, "actor":TEXT},
        {"conflict_id":"conflict-a","reviewed_revision":"0"*64,"choice":"proposed"},
        ("conflict_id","reviewed_revision","choice"), handler=editing),
    "game.play.capture": command("從指定試玩步擷取許可欄位成為提案",
        {"tick":UINT, "scene_id":TEXT, "entities":NAMES, "fields":NAMES, "actor":TEXT},
        {"tick":60,"scene_id":"lighthouse","entities":["p1"],"fields":["position"]},
        ("tick","scene_id","entities","fields"), target="instance", handler=editing),
}
