"""可在一般 Python 讀取的網格操作描述。"""


def _spec(description, params, *, required=("name",), writes=True, schema=None):
    return dict(description=description, target="scene", params=params,
                required=list(required), result=["revision", "results"],
                writes=writes, blender=True, schema=schema or {})


XYZ = {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "number"}}
ORIGIN = [0.0, 0.0, 0.0]
COMMANDS = {
    "mesh.data": _spec("以公尺頂點和從零起算的面索引建立網格",
                       {"name": "Triangle", "vertices": [[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]],
                        "faces": [[0, 1, 2]], "location": ORIGIN, "smooth": False},
                       required=("name", "vertices", "faces"),
                       schema={"vertices": {"type": "array", "items": XYZ},
                               "faces": {"type": "array", "items": {"type": "array", "minItems": 3,
                                                                     "items": {"type": "integer"}}},
                               "location": XYZ}),
    "mesh.cube": _spec("建立方塊，dimensions 三軸尺寸優先於 size 邊長",
                       {"name": "Cube", "size": 2., "dimensions": [2., 2., 2.], "location": ORIGIN},
                       schema={"dimensions": XYZ, "location": XYZ}),
    "mesh.sphere": _spec("建立 UV 球體，半徑以公尺表示",
                         {"name": "Ball", "radius": 1., "segments": 32, "location": ORIGIN,
                          "smooth": True}, schema={"location": XYZ}),
    "mesh.cylinder": _spec("沿 Z 軸建立圓柱，公尺半徑與高度",
                           {"name": "Vase", "radius": 0.15, "depth": 0.4, "segments": 32,
                            "location": [0., 0., 2.], "smooth": False}, schema={"location": XYZ}),
    "mesh.bevel": _spec("直接倒角網格邊，寬度以物件局部公尺表示",
                        {"name": "Cube", "width": 0.02, "segments": 3}, required=("name", "width")),
    "select.faces": _spec("按法線方向與角度容差選面，回傳求值後的面 ID、位置和面積",
                          {"name": "Cube", "direction": "up", "tolerance": 5., "space": "world"},
                          writes=False),
    "spatial.place": _spec("保留水平位置，在底部中心正下方的支撐面放置，gap 為公尺",
                           {"name": "Vase", "on": "Cube", "gap": 0.}, required=("name", "on")),
    "spatial.distance": _spec("量測底面中心沿世界負 Z 至支撐面的垂直間距（公尺）",
                              {"name": "Vase", "other": "Cube"}, required=("name", "other"),
                              writes=False),
}
