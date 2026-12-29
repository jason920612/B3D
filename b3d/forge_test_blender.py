"""Blender 內部驗收。以兩次獨立啟動驗證建立及重開，量測模式不寫入場景。"""
from array import array
import hashlib
import itertools
import json
import math
from pathlib import Path
import sys

import bpy


_CUBE_ID = "b3d-validation-cube"
_EPSILON = 1e-6


def require(condition, message):
    if not condition:
        raise ValueError(message)


def create(path, road):
    require(not path.exists(), "拒絕覆寫已存在的驗收場景")
    # 保留本次啟動註冊的擴充，僅移除預設場景物件。
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)
    scene = bpy.context.scene
    scene.unit_settings.system = "METRIC"
    scene.unit_settings.scale_length = 1
    bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 0))
    cube = bpy.context.active_object
    cube.name = "B3D Cube"
    cube["b3d_id"] = _CUBE_ID
    if road:
        result = bpy.ops.mesh.b3d_road(width=6.0, length=10.0, segments=4)
        require("FINISHED" in result, "道路操作未完成")
        require(bpy.context.active_object.name == "B3D Road", "作用中物件不是 B3D Road")
    bpy.context.view_layer.update()
    result = bpy.ops.wm.save_as_mainfile(filepath=str(path), compress=True)
    require("FINISHED" in result, "無法儲存驗收場景")


def check_mesh(obj, expected_faces, expected_area):
    """逐點對應至已知道路或立方體的世界座標，不依賴頂點或面的列舉順序。"""
    require(obj is not None and obj.type == "MESH", "驗收網格不存在")
    mesh = obj.data
    coords = set().union(*expected_faces)
    require(len(mesh.vertices) == len(coords), f"{obj.name} 頂點數不符")
    keys = []
    for vertex in mesh.vertices:
        point = tuple(obj.matrix_world @ vertex.co)
        match = next((c for c in coords if math.dist(point, c) <= _EPSILON), None)
        require(match is not None, f"{obj.name} 頂點位置不符 {point}")
        keys.append(match)
    require(set(keys) == coords, f"{obj.name} 重複或缺少頂點")
    require(len(mesh.polygons) == len(expected_faces), f"{obj.name} 面數不符")
    actual_faces = []
    for face in mesh.polygons:
        require(len(face.vertices) == 4, f"{obj.name} 預期均為四邊面")
        actual_faces.append(frozenset(keys[i] for i in face.vertices))
    require(set(actual_faces) == set(expected_faces), f"{obj.name} 面連接不符")
    edges = {frozenset((a, b)) for face in expected_faces
             for a, b in itertools.combinations(face, 2) if sum(x != y for x, y in zip(a, b)) == 1}
    actual_edges = [frozenset(keys[i] for i in edge.vertices) for edge in mesh.edges]
    require(len(actual_edges) == len(edges) and set(actual_edges) == edges, f"{obj.name} 邊連接不符")
    area = math.fsum(face.area for face in mesh.polygons)
    require(abs(area - expected_area) <= _EPSILON, f"{obj.name} 面積不符 {area}")
    return dict(name=obj.name, vertices=len(keys), faces=len(actual_faces), area=area,
                dimensions=list(obj.dimensions))


def check_bend():
    """以非零彎曲量重跑原生操作，檢查端點及實際位移，不把探針寫入場景。"""
    result = bpy.ops.mesh.b3d_road(width=6.0, length=10.0, segments=4, bend=2.0)
    require("FINISHED" in result, "彎道操作未完成")
    obj = bpy.context.active_object
    require(obj is not None and obj.type == "MESH" and obj.name != "B3D Road",
            "彎道操作沒有建立獨立的驗收網格")
    mesh = obj.data
    try:
        gain = obj.get("b3d_bend_gain")
        require(isinstance(gain, (float, int)) and math.isfinite(gain) and gain != 0,
                "彎道增益無效")
        require(obj.get("b3d_bend") == 2 and len(mesh.vertices) == 10, "彎道參數或頂點數不符")
        rows = sorted((v.co.y, v.co.x, v.co.z) for v in mesh.vertices)
        for i, expected in enumerate((0, 2 * gain, 0, -2 * gain, 0)):
            for side, x in enumerate((-3, 3)):
                y, actual, z = rows[2 * i + side]
                require(math.isclose(actual, x + expected, rel_tol=_EPSILON, abs_tol=_EPSILON)
                        and abs(y - i * 2.5) <= _EPSILON and abs(z) <= _EPSILON,
                        f"彎道第 {i} 排位移或端點不符")
        offset = (rows[2][1] + rows[3][1]) / 2
        require(offset != 0, "非零彎曲量未產生實際位移")
        return dict(bend_gain=gain, bend_offset=offset)
    finally:
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def check_fixture(scene, road):
    require(len(scene.objects) == 1 + int(road), "驗收物件數量不符")
    require(scene.unit_settings.system == "METRIC" and scene.unit_settings.scale_length == 1,
            "場景未保留公尺單位")
    corners = list(itertools.product((-1, 1), repeat=3))
    faces = [frozenset(p for p in corners if p[axis] == v) for axis in range(3) for v in (-1, 1)]
    obj = scene.objects.get("B3D Cube")
    cube = check_mesh(obj, faces, 24)
    require(obj.get("b3d_id") == _CUBE_ID, "立方體永久識別遺失或不符")
    cube["id"] = obj["b3d_id"]
    if not road:
        return cube, None
    obj = scene.objects.get("B3D Road")
    faces = [frozenset((x, y * 2.5, 0) for y in (i, i + 1) for x in (-3, 3)) for i in range(4)]
    result = check_mesh(obj, faces, 60)
    for field, value in dict(node="B3D Road", width=6, length=10, segments=4).items():
        require(obj.get("b3d_" + field) == value, f"道路屬性 {field} 不符")
        result[field] = value
    result.update(check_bend())
    return cube, result


def measure(scene):
    """用固定順序串流計算原生資料摘要，不納入程序識別、檔案路徑或時間。"""
    digest = hashlib.sha256()

    def feed(data):
        digest.update(json.dumps(data, ensure_ascii=False, allow_nan=False,
                                 separators=(",", ":")).encode("utf-8"))
        digest.update(b"\n")

    def feed_array(collection, attribute, size, code):
        values = array(code, [0]) * (len(collection) * size)
        collection.foreach_get(attribute, values)
        if sys.byteorder != "little":
            values.byteswap()
        digest.update(values)

    vertices = faces = lights = 0
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in sorted(scene.objects, key=lambda o: (o.name, str(o.get("b3d_id", "")))):
        feed([obj.name, obj.type, obj.get("b3d_id"), [list(row) for row in obj.matrix_world],
              [s.material.name if s.material else None for s in obj.material_slots]])
        if obj.type == "MESH":
            # 必須比較求值後的網格。幾何節點在不同引擎中可能共用一個空白來源。
            mesh = obj.evaluated_get(depsgraph).data
            vertices += len(mesh.vertices)
            faces += len(mesh.polygons)
            feed([len(mesh.vertices), len(mesh.edges), len(mesh.polygons), len(mesh.loops)])
            feed_array(mesh.vertices, "co", 3, "f")
            feed_array(mesh.edges, "vertices", 2, "i")
            feed_array(mesh.loops, "vertex_index", 1, "i")
            feed_array(mesh.polygons, "loop_start", 1, "i")
            feed_array(mesh.polygons, "material_index", 1, "i")
        elif obj.type == "LIGHT":
            lights += int(not obj.hide_render and obj.data.energy > 0)
            feed([obj.data.type, obj.data.energy, list(obj.data.color), obj.hide_render])
        elif obj.type == "CAMERA":
            feed([obj.data.type, obj.data.lens, obj.data.ortho_scale])
    return dict(objects=len(scene.objects), vertices=vertices, faces=faces,
                geometry_digest=digest.hexdigest(), lights=lights,
                camera=scene.camera.name if scene.camera else None, frame=scene.frame_current,
                frame_start=scene.frame_start, frame_end=scene.frame_end,
                fps=scene.render.fps / scene.render.fps_base)


def main():
    mode, suite, output, blend = sys.argv[sys.argv.index("--") + 1:]
    path = Path(blend).resolve()
    require(mode in ("create", "reopen", "measure"), "未知驗收模式")
    capabilities = {"road": "b3d_road" in dir(bpy.ops.mesh),
                    "core_road": hasattr(bpy.types, "GeometryNodeB3DRoad")}
    if mode != "measure":
        require(suite in ("city-node", "smoke"), "未知驗收套件")
        require(suite != "city-node" or capabilities["road"], "未發現 mesh.b3d_road")
    if mode == "create":
        create(path, suite == "city-node")
    require(bpy.data.filepath and Path(bpy.data.filepath).resolve() == path, "實際開啟檔案與要求不符")
    bpy.context.view_layer.update()
    scene = bpy.context.scene
    cube, road = (None, None) if mode == "measure" else check_fixture(scene, suite == "city-node")
    result = dict(protocol="1.0", version=".".join(map(str, bpy.app.version)),
                  capabilities=capabilities, metrics=measure(scene), cube=cube, road=road)
    with Path(output).open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, allow_nan=False)


if __name__ == "__main__":
    main()
