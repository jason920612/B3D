"""原生操作機器可讀清單，可在未啟動 Blender 時探索。"""

COMMANDS = {
    "api.coverage": {
        "description": "依目前引擎建置列出操作器、RNA 型別或 Object 屬性與已開放路徑",
        "params": {"query": "shade", "kind": "operator", "offset": 0, "limit": 20},
        "required": [], "result": ["environment", "items", "total", "next_offset"],
        "schema": {"kind": {"type": "string", "enum": ["operator", "rna", "property"]},
                   "offset": {"type": "integer", "minimum": 0},
                   "limit": {"type": "integer", "minimum": 1, "maximum": 500}},
        "writes": False, "blender": True,
    },
    "api.describe": {
        "description": "讀取 Blender 原生識別與參數描述，未開放的識別亦可查詢",
        "params": {"identifier": "object.shade_smooth"}, "required": ["identifier"],
        "result": ["environment", "identifier", "description", "paths", "verified"],
        "writes": False, "blender": True,
    },
    "api.get": {
        "description": "按物件名稱或 ID 讀取資料，省略 field 可取得完整變換與世界座標外框",
        "target": "scene", "params": {"name": "Cube", "field": "dimensions"},
        "required": ["name"], "result": ["revision", "results"],
        "writes": False, "blender": True,
    },
    "api.set": {
        "description": "設定 location、rotation_euler（弧度）、scale 或 dimensions 三維向量",
        "target": "scene", "params": {"name": "Cube", "field": "location", "value": [1., 2., 3.]},
        "schema": {"value": {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "number"}}},
        "required": ["name", "field", "value"], "result": ["revision", "results"],
        "writes": True, "blender": True,
    },
    "api.call": {
        "description": "對單一可編輯網格執行 object.shade_smooth 或 object.shade_flat",
        "target": "scene", "params": {"name": "Cube", "operator": "object.shade_smooth"},
        "required": ["name", "operator"], "result": ["revision", "results"],
        "writes": True, "blender": True,
    },
}
