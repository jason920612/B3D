"""M11 明選固定影格的 Blender 材質通道。"""
from . import B3DError
from .game_commands import FLAG, TEXT, UINT, native_operation, record

CHANNELS = ("base_color", "roughness", "metallic", "opacity", "normal", "emission")
REQUIRED = ("scene", "entity_id", "slot", "uv", "frame", "channels", "material_id")
SOURCE = record({
    "path": TEXT, "source_digest": TEXT, "dependency_root": TEXT, "asset_id": TEXT, "revision": TEXT,
    "scene": TEXT, "entity_id": TEXT, "slot": UINT, "uv": TEXT, "material_id": TEXT,
    "frame": {"type": "integer", "minimum": -1048574, "maximum": 1048574},
    "channels": {"type": "array", "items": {"enum": list(CHANNELS)}, "minItems": 1, "uniqueItems": True},
    "emission_cd_m2_per_unit": {"type": "number", "exclusiveMinimum": 0},
    "coverage": {"enum": ["opaque", "blend", "mask"]},
    "cutoff": {"type": "number", "minimum": 0, "maximum": 1},
}, REQUIRED)
DIM = {"type": "integer", "minimum": 1, "maximum": 4096}


def validate(request):
    from .m8_store import checked
    p = request["parameters"]
    if p["allow_bake"] is not True:
        raise B3DError("INVALID_ARGUMENT", "只在明示 allow_bake=true 時烘焙副本。")
    names = set()
    channels = 0
    for src in p["sources"]:
        keys = src.keys() & {"path", "source_digest", "asset_id", "revision"}
        if keys not in ({"path", "source_digest"}, {"asset_id", "revision"}):
            raise B3DError("INVALID_ARGUMENT", "來源請指定 path、source_digest 或 asset_id、revision。")
        checked(src.get("revision", src.get("source_digest")))
        if "asset_id" in src and "dependency_root" in src:
            raise B3DError("INVALID_ARGUMENT", "M8 固定版本不接受新的依賴根目錄。")
        if src["material_id"] in names:
            raise B3DError("INVALID_ARGUMENT", "同一候選的 material_id 不可重複。")
        names.add(src["material_id"])
        channels += len(src["channels"])
        if "emission" in src["channels"] and not src.get("emission_cd_m2_per_unit", 0) > 0:
            raise B3DError("INVALID_ARGUMENT", "發光通道需要明示從來源強度至 cd/m² 的換算。")
        if "opacity" in src["channels"] and src.get("coverage") not in ("mask", "blend"):
            raise B3DError("INVALID_ARGUMENT", "烘焙 opacity 須明選 mask 或 blend。")
        if "opacity" not in src["channels"] and src.get("coverage", "opaque") != "opaque":
            raise B3DError("INVALID_ARGUMENT", "非 opaque 模式須選 opacity。")
        if "cutoff" in src and src.get("coverage") != "mask":
            raise B3DError("INVALID_ARGUMENT", "只有 mask 使用 cutoff。")
    # 限制原生 JSON 管道封包，另在傳送前核對實際位元組數。
    if channels * p["width"] * p["height"] > 524288:
        raise B3DError("RESOURCE_EXHAUSTED", "一組材質的所有通道合計最多 524288 個 texel。")


def bake(root, request):
    from .m11_bake import execute
    return execute(root, request)


COMMANDS = {
    "game.material.bake": native_operation(
        "在 Blender 副本烘焙已選 UV0 通道至固定影格，驗證後發布可用於 lit 的材質候選。",
        schema={"sources": {"type": "array", "minItems": 1, "maxItems": 32, "items": SOURCE},
                "width": DIM, "height": DIM, "profiles": {"type": "array", "minItems": 1,
                "uniqueItems": True, "items": TEXT}, "allow_bake": FLAG, "blender": TEXT, "build_id": TEXT},
        params={"sources": [{"asset_id": "coast", "revision": "0"*64, "scene": "Scene", "entity_id": "object:Rail",
                             "slot": 0, "uv": "UVMap", "frame": 1, "channels": ["base_color", "roughness"],
                             "material_id": "rail"}], "width": 128, "height": 128, "profiles": ["G1"], "allow_bake": True},
        required=("sources", "width", "height", "profiles", "allow_bake"),
        handler=bake, validate_request=validate, writes=True, persistent=True,
        result={"candidate": TEXT, "materials": {"type": "array"}, "bakes": {"type": "array"}}),
}
