"""M11 材質候選與光度校正。"""
from . import B3DError
from .game_commands import TEXT, FLAG, UINT, native_operation, record

NAMES = {"type": "array", "items": TEXT, "minItems": 1, "uniqueItems": True}
OBJECT = {"type": "object"}
VIEW = record({"world_id": TEXT, "instance_id": TEXT, "camera_id": TEXT, "tick": UINT, "snapshot_digest": TEXT},
              ("world_id", "instance_id", "camera_id", "tick"))


def _validate_lighting(request):
    p = request["parameters"]
    if p.get("bake") and "view" not in p:
        raise B3DError("INVALID_ARGUMENT", "請指定烘焙使用的 view。")


COMMANDS = {
    "game.material.compile": native_operation(
        "編譯材質及各畫質變體，成功後回傳可固定的候選版本。",
        schema={"material_ids": NAMES, "profiles": NAMES, "materials": OBJECT, "overrides": OBJECT},
        params={"material_ids": ["rail"], "profiles": ["G1"],
                "materials": {"rail": {"base_color": [.4, .45, .5], "metallic": 1, "roughness": .35}}},
        required=("material_ids", "profiles", "materials"), persistent=True, writes=True,
        result={"candidate": TEXT, "materials": {"type": "array"}}),
    "game.lighting.validate": native_operation(
        "執行光源、白爐、陰影和曝光校正，查詢原始讀值與烘焙依賴。",
        schema={"optics_backend": {"enum": ["cpu", "d3d12"], "default": "cpu"},
                "adapter_id": TEXT, "debug": FLAG,
                "fixtures": {**NAMES, "items": {"enum": ["photometry", "furnace", "shadow", "exposure"]}},
                "profile": TEXT, "bake": FLAG, "lighting": OBJECT, "environment": OBJECT,
                "view": VIEW, "width": {"type": "integer", "minimum": 1},
                "height": {"type": "integer", "minimum": 1}},
        params={"fixtures": ["photometry", "furnace", "shadow", "exposure"], "profile": "G1", "bake": False},
        persistent=True, validate_request=_validate_lighting, result={"candidate": TEXT, "measurements": OBJECT}),
}

