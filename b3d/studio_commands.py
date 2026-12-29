"""一般場景的可探索 CLI 契約。"""

_FIELDS = ["scene_id", "revision", "scene_revision", "objects", "results", "artifacts"]
_STEPS = {"type": "array", "items": {"type": "object"}}
COMMANDS = {
    "scene.create": {
        "description": "建立獨立公尺制場景，可附 steps 或 file 一次完成初始建模",
        "params": {"name": "Studio"}, "schema": {"steps": _STEPS, "file": {"type": "string"}},
        "required": ["name"], "result": _FIELDS, "writes": True, "blender": True,
    },
    "scene.run": {
        "description": "在同一 Blender 程序執行多個步驟，以 steps 或 file 輸入，整組成功才發布",
        "target": "scene", "params": {"steps": [{"operation": "mesh.cube", "parameters": {"name": "Block", "size": 2}}]},
        "schema": {"steps": _STEPS, "file": {"type": "string"}}, "required": [],
        "result": _FIELDS, "writes": True, "blender": True,
    },
    "scene.inspect": {
        "description": "查詢一般場景的來源、物件、版本和成果路徑，可指定歷史 revision",
        "target": "scene", "params": {}, "schema": {"revision": {"type": "string"}},
        "required": [], "result": _FIELDS, "writes": False, "blender": False,
    },
    "scene.list": {
        "description": "列出工作空間內的一般 Blender 場景",
        "params": {}, "required": [], "result": ["revision", "items"],
        "writes": False, "blender": False,
    },
}
