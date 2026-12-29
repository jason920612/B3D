"""M7 觀測、視窗與著色器。外層世界集合和視角保留原始次序傳給宿主。"""
from functools import partial

from . import B3DError
from .game_commands import FLAG, POS, TEXT, UINT, native_operation, record

render = partial(native_operation, runtime="m7", base_revision="forbidden")
BACKENDS = ["vulkan", "d3d12"]
DEVICE = {"backend": {"enum": ["auto", *BACKENDS], "default": "auto"}, "adapter_id": TEXT}
DRAW = {**DEVICE, "debug": FLAG, "shading": {"enum": ["unlit", "preview"], "default": "unlit"}}
CAMERA = {**TEXT, "description": "內建相機 main、harbor、quad、ray8、ray9、ortho、grid。"}
VIEW = {"world_id": TEXT, "instance_id": TEXT, "tick": UINT, "camera_id": CAMERA, "snapshot_digest": TEXT}
EXAMPLE = {"world_id": "coast", "instance_id": "run-a", "tick": 0, "camera_id": "main"}
PLANES = ["color", "scene_linear", "depth_m", "normal_world", "instance_id"]
LIT_PLANES = ["sky", "motion_px", "motion_valid", "scene_linear_f32"]
ITEMS = {"items": {"type": "array", "items": {"type": "object"}}, "metrics": {"type": "object"}}
BUILD = {"source_digest": "builtin", "entries": ["VSMain", "PSMain"], "defines": {}, "backends": BACKENDS}


def _capture(request):
    params = request["parameters"]
    if not {view["world_id"] for view in params["views"]} <= set(request["targets"]):
        raise B3DError("INVALID_ARGUMENT", "views 的世界必須包含在 targets 內。")
    if params.get("fail_rebuild") and "inject_fault" not in params:
        raise B3DError("INVALID_ARGUMENT", "fail_rebuild 需要指定 inject_fault。")
    if any(i >= len(params["views"]) for i in params.get("cancel_indices", [])):
        raise B3DError("INVALID_ARGUMENT", "cancel_indices 超出視角範圍。")


def _inspect(request):
    p = request["parameters"]
    if ("task_id" in p) == ("window_id" in p) or ("window_id" in p and len(p) > 1):
        raise B3DError("INVALID_ARGUMENT", "請指定 task_id 或 window_id 其中一項。")


def _window(request):
    p = request["parameters"]
    if p["action"] == "open":
        if "window_id" in p or not p.get("width") or not p.get("height") or "view" not in p:
            raise B3DError("INVALID_ARGUMENT", "開啟視窗需要 view 和正數尺寸，請省略 window_id。")
        if request.get("targets") != [p["view"]["world_id"]]:
            raise B3DError("INVALID_ARGUMENT", "請指定 view 所屬世界為目標。")
        if not p.get("follow_latest") and "tick" not in p["view"]:
            raise B3DError("INVALID_ARGUMENT", "固定視角需要 tick。")
    else:
        fields = {"action", "window_id"}
        if p["action"] == "resize":
            fields.update({"width", "height"})
        if p.keys() != fields:
            raise B3DError("INVALID_ARGUMENT", "視窗管理欄位不符。", {"expected": sorted(fields)})


COMMANDS = {
    "game.render.probe": render(
        "探測離屏與視窗裝置、後端限制及排除原因，無須工作空間。", DEVICE,
        result={"adapters": {"type": "array"}, "available": FLAG,
                "backend": {"type": ["string", "null"]}, "adapter_id": {"type": ["string", "null"]}}),
    "game.render.capture": native_operation(
        "唯讀擷取已提交快照，傳入像素尺寸及逐視角相機，回傳各平面產物清單。可用 task get 續查。",
        {**DRAW, "width": POS, "height": POS, "allow_degraded": {**FLAG, "default": False},
         "views": {"type": "array", "minItems": 1,
                   "items": record(VIEW, ("world_id", "instance_id", "tick", "camera_id"))},
         "planes": {"type": "array", "minItems": 1, "items": {"enum": PLANES + LIT_PLANES}, "uniqueItems": True},
         "manifest_digest": TEXT,
         "shading": {"enum": ["unlit", "preview", "lit"], "default": "unlit"},
         "profile": TEXT, "lighting": {"type": "object"}, "environment": {"type": "object"},
         "budget_bytes": POS, "cancel_indices": {"type": "array", "items": UINT, "uniqueItems": True},
         "inject_fault": {"enum": ["submit", "wait", "readback"]}, "fail_rebuild": FLAG},
        {"views": [EXAMPLE], "width": 256, "height": 256, "planes": PLANES},
        ("views", "width", "height", "planes"), target="world", multi=True, persistent=True,
        result={**ITEMS, "device": {"type": "object"}, "backend": TEXT, "adapter_id": TEXT,
                "generation": UINT, "graph": {"type": "object"}, "shader_digest": TEXT},
        runtime="m7", validate_request=_capture),
    "game.render.inspect": render(
        "依 task_id 或 window_id 查閱裝置、視角、資源和診斷。",
        {"task_id": TEXT, "window_id": TEXT, "view_index": UINT,
         "pixel": {"type": "array", "items": UINT, "minItems": 2, "maxItems": 2}},
        {"task_id": "game_" + "0" * 32}, result={**ITEMS, "task_id": TEXT, "window_id": TEXT},
        constraints={"oneOf": [{"required": ["task_id"]}, {"required": ["window_id"], "maxProperties": 1}]},
        validate_request=_inspect),
    "game.render.window": render(
        "開啟視窗需指定單一世界及 view。以 window_id 縮放或關閉，零像素尺寸暫停呈現。",
        {**DRAW, "action": {"enum": ["open", "resize", "close"]}, "width": UINT, "height": UINT,
         "view": record(VIEW, ("world_id", "instance_id", "camera_id")), "window_id": TEXT,
         "manifest_digest": TEXT, "allow_degraded": {**FLAG, "default": False}, "budget_bytes": POS,
         "vsync": FLAG, "follow_latest": FLAG, "readback": FLAG, "background": FLAG,
         "lease_ms": {**POS, "maximum": 86400000, "default": 3600000}},
        {"action": "open", "view": EXAMPLE, "width": 640, "height": 360}, ("action",),
        target="world", optional_target=True, writes=True, result={"window_id": TEXT, "manifest": {"type": "object"}},
        constraints={"oneOf": [
            {"properties": {"action": {"const": "open"}, "width": POS, "height": POS},
             "required": ["view", "width", "height"], "not": {"required": ["window_id"]},
             "if": {"properties": {"follow_latest": {"const": True}}, "required": ["follow_latest"]},
             "else": {"properties": {"view": {"required": ["tick"]}}}},
            {"properties": {"action": {"const": "resize"}}, "required": ["window_id", "width", "height"],
             "maxProperties": 4},
            {"properties": {"action": {"const": "close"}}, "required": ["window_id"], "maxProperties": 2},
        ]}, validate_request=_window),
    "game.shader.build": render(
        "建置指定後端的 HLSL 候選。source_digest 可填 builtin 或內嵌 source 的 SHA-256。",
        {"source_digest": TEXT, "source": TEXT, "activate": FLAG,
         "entries": {"type": "array", "minItems": 1, "items": TEXT, "uniqueItems": True},
         "defines": {"type": "object", "additionalProperties": TEXT},
         "backends": {"type": "array", "minItems": 1, "items": {"enum": BACKENDS}, "uniqueItems": True}},
        BUILD, tuple(BUILD), writes=True, persistent=True,
        result={"manifest": {"type": "object"}, "shader_digest": TEXT, "activated": FLAG, "manifest_path": TEXT}),
}
