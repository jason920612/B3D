"""固定步進動畫和隔離過場預覽。"""
import json

from . import B3DError
from .game_commands import FLAG, TEXT, UINT, native_operation

OBJ = {"type": "object"}
REF = {"type": ["object", "string"]}
IDS = {"type": "array", "items": TEXT, "minItems": 1, "uniqueItems": True}
VEC = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
TAKE = {"timebase": 30, "samples": [{"seq": 0, "bones": {"root": {"translation": [0, 0, 0]}}}]}
ACTOR = {"entity_ids": ["guard"], "tick": 0}
COMMON = {"entity_ids": IDS, "tick": UINT}


def prepare(root, request):
    from .game import data_root, execute_native
    p = dict(request["parameters"])
    if "gltf" in p:
        from .m13_gltf import import_animation
        options = dict(p.pop("gltf"))
        path = (root / options.pop("path")).resolve()
        if "dependency_root" in options:
            options["dependency_root"] = str((root / options["dependency_root"]).resolve())
        p = {**import_animation(path, options), **p}

    def expand(ref):
        if not isinstance(ref, dict):
            return ref
        if "asset_id" in ref and "revision" in ref and "entity_id" in ref:
            from .m8_store import read
            folder = data_root(root, request.get("branch", "main")) / "assets"
            source = read(folder, ref["asset_id"], ref["revision"])
            try:
                return source["asset"]["nodes"][ref["entity_id"]]["components"]["animation"][ref["component"]]
            except KeyError as exc:
                raise B3DError("NOT_FOUND", "指定版本沒有此動畫元件。") from exc
        if "file" in ref:
            try:
                return json.loads((root / ref["file"]).read_text(encoding="utf-8-sig"))
            except (ValueError, OSError, TypeError) as exc:
                raise B3DError("INVALID_ARGUMENT", "無法讀取動畫 JSON。") from exc
        return ref

    for key in list(p):
        if key.endswith("_ref"):
            p[key] = expand(p[key])
    if "clip_refs" in p:
        p["clip_refs"] = [expand(ref) for ref in p["clip_refs"]]
    return execute_native(root, {**request, "parameters": p})


def validate_request(request):
    p = request["parameters"]
    if request["operation"] == "game.animation.compile" and "gltf" not in p:
        if not {"skeleton_ref", "binding_ref", "clip_refs", "graph_ref"} <= p.keys():
            raise B3DError("INVALID_ARGUMENT", "請指定 glTF 或完整的骨架、綁定、片段與動畫圖。")
    if p.get("action") == "seek" and "time" not in p:
        raise B3DError("INVALID_ARGUMENT", "跳轉需提供 time。")
    if p.get("action") == "set" and "inputs" not in p:
        raise B3DError("INVALID_ARGUMENT", "設定需提供 inputs。")


def command(label, schema, example, asset=False, required=None, constraints=None):
    return native_operation(label, schema, example, tuple(example) if required is None else required,
                            target="asset" if asset else "instance", multi=True, writes=True,
                            persistent=asset, result={"items": {"type": "array", "items": OBJ}},
                            handler=prepare if asset else None, constraints=constraints,
                            validate_request=validate_request)


COMMANDS = {
    "game.animation.capture": command("清理動捕取樣並封存來源與修正層。",
        {"source_ref": REF, "calibration_ref": REF, "timebase": {"type": ["integer", "object"]},
         "gap_policy": OBJ, "contact_labels": OBJ, "overrides": OBJ, "previous_take": TEXT, "smoothing": {"type": "number"}},
        {"source_ref": TAKE, "calibration_ref": {}, "timebase": 30,
         "gap_policy": {"max_gap": 2, "long_gap": "hold"}}, True),
    "game.animation.compile": command("驗證骨架、動捕片段和動畫圖，發布固定版本。",
        {**{key + "_ref": REF for key in ("skeleton", "binding", "graph", "face", "sequence", "physics")},
         "clip_refs": {"type": "array", "minItems": 1, "items": REF},
         "gltf": {"type": "object", "properties": {"path": TEXT, "skin_index": UINT,
                  "animation_index": UINT, "dependency_root": TEXT}, "required": ["path"], "additionalProperties": False}},
        {"skeleton_ref": {"bones": [{"id": "root"}]}, "binding_ref": {},
         "clip_refs": [TAKE], "graph_ref": {}}, True, required=(),
        constraints={"anyOf": [{"required": ["gltf"]},
                               {"required": ["skeleton_ref", "binding_ref", "clip_refs", "graph_ref"]}]}),
    "game.animation.play": command("排程角色動畫、更新輸入或停止播放。",
        {**COMMON, "graph_digest": TEXT, "action": {"enum": ["start", "set", "stop"]},
         "inputs": OBJ, "movement_owner": {"enum": ["animation", "gameplay"]},
         "position_m": VEC, "previous_position_m": VEC, "physics_ref": OBJ},
        {**ACTOR, "graph_digest": "digest", "action": "start"}),
    "game.animation.inspect": command("讀取快照或推進獨立預覽。Windows M7 可在 channels 指定 graphics_d3d12 或 graphics_vulkan，檢視含 indices 的骨架網格並讀回頂點與 PNG。graphics_d3d12_dxr 另要求 DXR 1.1 與 SM 6.5，使用同幀 GPU 變形頂點計算日光陰影。",
        {**COMMON, "channels": IDS, "rollback": FLAG, "graphics_debug": FLAG}, {**ACTOR, "channels": ["bones", "sockets"]},
        required=("tick", "entity_ids")),
    "game.animation.ragdoll": command("在固定步邊界交接角色控制並檢查復原淨空。",
        {**COMMON, "mode": {"enum": ["fall", "recover"]}, "event_id": TEXT, "impulse_ns": VEC,
         "point_m": VEC, "already_sampled": FLAG, "bone_id": TEXT, "recovery_ticks": UINT,
         "support_velocity_mps": VEC, "drive_acceleration_mps2": {"type": "number"}, "floor_z_m": {"type": "number"},
         "obstacles": {"type": "array", "items": OBJ}, "partition_ready": FLAG,
         "gravity_mps2": VEC, "support": FLAG},
        {**ACTOR, "mode": "fall"}),
    "game.cinematic.control": command("控制鏡頭與角色軌道，跳轉僅供獨立預覽。",
        {"tick": UINT, "time": UINT, "sequence_digest": TEXT, "bindings": OBJ,
         "partition_ready": FLAG, "assets_ready": FLAG, "action": {"enum": ["play", "pause", "seek", "skip", "stop"]}},
        {"tick": 0, "action": "play", "sequence_digest": "digest", "bindings": {"lead": "guard"}}),
}
