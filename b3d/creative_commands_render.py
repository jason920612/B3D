"""P09 取景、合成與模型輸出契約。"""

_SHOT = {"angle": "perspective", "width": 960, "height": 640, "samples": 8,
         "transparent": False, "focus": []}
_SCHEMA = {
    "angle": {"type": "string", "enum": ["camera", "perspective", "front", "top"]},
    "focus": {"type": "array", "items": {"type": "string"}},
    "width": {"type": "integer", "minimum": 16, "maximum": 16384},
    "height": {"type": "integer", "minimum": 16, "maximum": 16384},
    "samples": {"type": "integer", "minimum": 1, "maximum": 4096},
}
_BASE = {"target": "scene", "required": [], "result": ["revision", "results"],
         "writes": False, "blender": True}
COMMANDS = {
    "render.image": {
        **_BASE, "description": "以場景相機或自動取景拍攝單幀 PNG，focus 限定取景物件",
        "params": {**_SHOT, "frame": 1}, "schema": _SCHEMA,
    },
    "render.animation": {
        **_BASE, "description": "依場景幀率輸出指定首尾影格間的無聲 MP4 或 PNG 序列",
        "params": {**_SHOT, "start": 1, "end": 24, "format": "mp4"},
        "schema": {**_SCHEMA, "format": {"type": "string", "enum": ["mp4", "png"]}},
    },
    "export.scene": {
        **_BASE, "description": "輸出含動畫的 GLB 或目前影格的 OBJ",
        "params": {"format": "glb"},
        "schema": {"format": {"type": "string", "enum": ["glb", "obj"]}},
    },
    "composite.setup": {
        **_BASE, "description": "以合成節點設定曝光及柔光，保留原本輸入",
        "params": {"exposure": 0.0, "glow": False}, "writes": True,
    },
}
