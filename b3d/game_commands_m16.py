"""M16 原生光傳輸與分頁。實例視圖和自給場景不可混用。"""

from . import B3DError
from .game_commands import FLAG, POS, TEXT, UINT, native_operation, record


def _validate_view(request):
    p = request["parameters"]
    if ("views" in p) == ("scene" in p):
        raise B3DError("INVALID_ARGUMENT", "請提供 views 或 scene 其中一項。")
    targets = set(request.get("targets", []))
    if targets and not {v["world_id"] for v in p.get("views", [])} <= targets:
        raise B3DError("INVALID_ARGUMENT", "views 指向的世界必須包含在 targets。")
    if "mask" in p and len(p["mask"]) != p["width"] * p["height"]:
        raise B3DError("INVALID_ARGUMENT", "mask 長度須符合畫面尺寸。")
    if "rebase" in p and "scene" not in p:
        raise B3DError("INVALID_ARGUMENT", "使用 views 時請分別指定各視圖的 rebase。")

OBJECT = {"type": "object"}
OBJECTS = {"type": "array", "items": OBJECT, "minItems": 1}
VIEW = record({"world_id": TEXT, "instance_id": TEXT, "camera_id": TEXT, "tick": UINT,
               "snapshot_digest": TEXT, "world_revision": TEXT, "play_instance": TEXT,
               "pose_bindings": {"type": "object", "additionalProperties": TEXT}},
              ("world_id", "instance_id", "camera_id", "tick"))
COMMON = {"width": {**POS, "maximum": 16384}, "height": {**POS, "maximum": 16384}, "scene": OBJECT}
VIEWS = {**COMMON, "views": {**OBJECTS, "items": VIEW}, "manifest_digest": TEXT,
         "materials": OBJECT, "lighting": OBJECT, "seed": UINT,
         "mask": {"type": "array", "items": FLAG},
         "planes": {"type": "array", "items": TEXT, "uniqueItems": True}}
PAGES = {"camera_path": OBJECTS, "budgets": OBJECT, "profile": TEXT, "audit": FLAG}
CELL = {"type": "array", "items": {**TEXT, "pattern": "^(0|-?[1-9][0-9]*)$"},
        "minItems": 3, "maxItems": 3}
REBASE = record({"source_cell": CELL, "cell_width_m": {**POS, "maximum": 65536},
                 "origin_cells": {"type": "array", "items": CELL, "minItems": 1}},
                ("source_cell", "cell_width_m", "origin_cells"))
STREAM_VIEW = {**VIEW, "properties": {**VIEW["properties"], "rebase": REBASE}}
EXAMPLE = {"width": 48, "height": 32,
           "views": [{"world_id": "coast", "instance_id": "run-a", "tick": 0, "camera_id": "main"}]}
SCENE = {"camera": {"position": [0, 0, 2], "target": [0, 0, 0], "up": [0, 1, 0], "fov_y_deg": 55},
         "triangles": [{"a": [-1, -1, 0], "b": [1, -1, 0], "c": [0, 1, 0],
                        "entity_id": "plate", "primitive_id": 0, "material": {"base_color": [1, 1, 1]}}]}
SOURCE = {"oneOf": [{"required": ["views"]}, {"required": ["scene"]}]}
COMMANDS = {
    "game.render.stream": native_operation(
        "逐視圖執行 CPU 分頁、探針、反射與時域重建。rebase 每幀指定一格原點，換格只重設該視圖歷史。",
        {**VIEWS, **PAGES, "views": {**OBJECTS, "items": STREAM_VIEW}, "rebase": REBASE,
         "temporal": OBJECT, "dev_generation": UINT, "page_generation": UINT},
        EXAMPLE, ("width", "height"), constraints=SOURCE, persistent=True, writes=True,
        result={"items": OBJECTS}, target="world", multi=True, optional_target=True, validate_request=_validate_view),
    "game.render.reference": native_operation(
        "對固定快照計算未濾波路徑追蹤影像。啟用 convergence 可執行八組種子與加倍測試。",
        {**VIEWS, "spp": {**POS, "maximum": 1048576}, "max_depth": {**POS, "maximum": 128},
         "jitter_px": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
         "convergence": FLAG, "error_budget": {"type": "number", "exclusiveMinimum": 0}},
        {**EXAMPLE, "spp": 4, "seed": 7}, ("width", "height", "spp", "seed"),
        constraints=SOURCE, persistent=True, writes=True, result={"items": OBJECTS},
        target="world", multi=True, optional_target=True, validate_request=_validate_view),
    "game.render.compare": native_operation(
        "核對場景與收斂條件，保存差異圖和誤差最大位置。",
        {"candidate_artifact": TEXT, "reference_artifact": TEXT,
         "metrics": {"type": "array", "items": {"enum": ["relative_y", "mae_rgb", "rmse_rgb"]}},
         "relative_limit": {"type": "number", "minimum": 0}},
        {"candidate_artifact": "candidate.json", "reference_artifact": "reference.json"},
        ("candidate_artifact", "reference_artifact"), writes=True,
        result={"status": TEXT, "reasons": {"type": "array", "items": TEXT}}),
    "game.render.trace": native_operation(
        "查詢完整三角網格的軟體射線事件及介電質分支。",
        {"scene": OBJECT, "rays": OBJECTS, "interfaces": OBJECTS},
        {"scene": SCENE, "rays": [{"ray_id": "center", "origin": [0, 0, 2],
                                    "direction": [0, 0, -1], "t_max_m": 3}]},
        ("scene",), result={"rays": {"type": "array", "items": OBJECT}}),
    "game.render.pages": native_operation(
        "沿相機路徑檢查叢集、貼圖圖集、配額及降級事件。",
        {**COMMON, **PAGES}, {"width": 32, "height": 32, "scene": SCENE, "audit": True},
        ("width", "height", "scene"), result={"frames": OBJECTS}),
}
