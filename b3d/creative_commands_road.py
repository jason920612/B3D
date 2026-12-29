"""引擎選用功能。可用性由該場景鎖定的 Blender 建置決定。"""

_BASE = {"target": "scene", "required": ["name"], "result": ["revision", "results"],
         "writes": True, "blender": True}
COMMANDS = {
    "mesh.road": {
        **_BASE, "description": "使用 mesh.b3d_road 原生 DLL 建立可編輯道路網格，需要擴充引擎",
        "params": {"name": "Road", "width": 6., "length": 10., "segments": 4,
                   "bend": 0., "location": [0., 0., 0.]},
    },
    "geometry.road": {
        **_BASE, "description": "建立保留 GeometryNodeB3DRoad 節點的道路，需要含該節點的核心引擎",
        "params": {"name": "Road", "lanes": 2, "lane_width": 3.5, "length": 24.,
                   "location": [0., 0., 0.]},
    },
}
