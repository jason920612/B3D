"""Blender 網格創建、法線選取和垂直接觸放置。"""
import math
from uuid import uuid4

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from b3d import B3DError
from b3d.creative_commands_mesh import COMMANDS


_AXES = {"up": (0, 0, 1), "down": (0, 0, -1), "right": (1, 0, 0),
         "left": (-1, 0, 0), "front": (0, -1, 0), "back": (0, 1, 0)}
_EPSILON = 1e-5


def _require(ok, message, **details):
    if not ok:
        raise B3DError("INVALID_ARGUMENT", message, details)


def _num(x, name, *, positive=False):
    _require(type(x) in (int, float) and -1e30 < x < 1e30 and (not positive or x > 0),
             "數值超出範圍。", parameter=name)
    return float(x)


def _xyz(value, name, *, positive=False):
    _require(isinstance(value, list) and len(value) == 3, "應提供 XYZ 三個座標。", parameter=name)
    return [_num(x, name, positive=positive) for x in value]


def _mesh(name):
    found = [obj for obj in bpy.context.scene.objects
             if obj.name == name or obj.get("b3d_id") == name]
    if not found:
        raise B3DError("NOT_FOUND", "找不到物件。", {"name": name})
    _require(len(found) == 1 and found[0].type == "MESH", "須指定唯一的網格物件。", name=name)
    return found[0]


def _segments(params, minimum, default):
    n = params.get("segments", default)
    _require(type(n) is int and minimum <= n <= 512, "segments 超出範圍。", minimum=minimum, maximum=512)
    return n


def _build_data(mesh, params):
    vertices = params.get("vertices")
    faces = params.get("faces")
    _require(isinstance(vertices, list) and vertices and isinstance(faces, list),
             "必須提供非空頂點陣列與面陣列。")
    points = [_xyz(vert, "vertices") for vert in vertices]
    for index, face in enumerate(faces):
        _require(isinstance(face, list) and len(face) >= 3
                 and all(type(i) is int and 0 <= i < len(points) for i in face)
                 and len(set(face)) == len(face), "面索引須為不重複、未越界的整數。", face=index)
    mesh.from_pydata(points, [], faces)
    mesh.update()
    _require(not mesh.validate() and all(p.area > 0 for p in mesh.polygons),
             "輸入網格存在重複或退化的面。")


def _create(op, name, params):
    _require(len(name.encode("utf-8")) <= 63 and "\x00" not in name, "物件名稱超出 Blender 範圍。")
    _require(not any(o.name == name or o.get("b3d_id") == name for o in bpy.data.objects),
             "已存在同名物件。", name=name)
    location = _xyz(params.get("location", [0., 0., 0.]), "location")
    smooth = params.get("smooth", op == "mesh.sphere")
    _require(type(smooth) is bool, "smooth 必須是布林值。")
    mesh = bpy.data.meshes.new(name)
    try:
        if op == "mesh.data":
            _build_data(mesh, params)
        else:
            bm = bmesh.new()
            try:
                if op == "mesh.cube":
                    size = _num(params.get("size", 2.), "size", positive=True)
                    dims = _xyz(params.get("dimensions", [size] * 3), "dimensions", positive=True)
                    bmesh.ops.create_cube(bm, size=1.)
                    bmesh.ops.scale(bm, vec=dims, verts=list(bm.verts))
                else:
                    radius = _num(params.get("radius", 1.), "radius", positive=True)
                    segments = _segments(params, 3, 32)
                    if op == "mesh.cylinder":
                        depth = _num(params.get("depth", 2.), "depth", positive=True)
                        bmesh.ops.create_cone(bm, segments=segments, radius1=radius, radius2=radius,
                                              depth=depth, cap_ends=True)
                    else:
                        bmesh.ops.create_uvsphere(bm, u_segments=segments,
                                                  v_segments=max(2, segments // 2), radius=radius)
                bm.to_mesh(mesh)
            finally:
                bm.free()
        if smooth:
            for poly in mesh.polygons:
                poly.use_smooth = True
        mesh.update()
    except Exception:
        bpy.data.meshes.remove(mesh)
        raise
    obj = bpy.data.objects.new(name, mesh)
    obj["b3d_id"] = "obj_" + uuid4().hex
    obj.location = location
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.update()
    return obj


def _bevel(obj, params):
    width = _num(params.get("width"), "width", positive=True)
    segments = _segments(params, 1, 3)
    _require(obj.mode == "OBJECT" and not obj.data.shape_keys, "倒角需要物件模式與無形態鍵的網格。")
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        edges = [edge for edge in bm.edges if edge.is_manifold]
        _require(edges, "網格沒有可倒角的流形邊。")
        bmesh.ops.bevel(bm, geom=edges, offset=width, segments=segments, profile=0.5,
                        affect="EDGES", clamp_overlap=True)
        if obj.data.users > 1:
            obj.data = obj.data.copy()
        bm.to_mesh(obj.data)
        obj.data.update()
    finally:
        bm.free()
    bpy.context.view_layer.update()


def _geometry(obj, world=True):
    """取用變形、修改器及物件矩陣求值後的網格。"""
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.data
    _require(len(mesh.vertices) > 0, "不能量測空網格。")
    points = [evaluated.matrix_world @ v.co if world else v.co.copy() for v in mesh.vertices]
    return points, [list(p.vertices) for p in mesh.polygons]


def _bounds(points):
    return {key: [fn(coord) for coord in zip(*points)] for key, fn in (("min", min), ("max", max))}


def _description(obj):
    points, faces = _geometry(obj)
    bounds = _bounds(points)
    return {"id": obj.get("b3d_id") or obj.name, "name": obj.name, "vertices": len(points),
            "faces": len(faces), "bounds": bounds, "location": list(obj.matrix_world.translation),
            "dimensions": list(Vector(bounds["max"]) - Vector(bounds["min"]))}


def _select(obj, params):
    direction = params.get("direction", "up")
    space = params.get("space", "world")
    tolerance = _num(params.get("tolerance", 5.), "tolerance")
    _require(space in ("world", "local") and 0 <= tolerance <= 180, "space 或 tolerance 不合法。")
    _require(isinstance(direction, str) and direction in _AXES, "未知的選面方向。", choices=list(_AXES))
    axis = Vector(_AXES[direction])
    limit = math.cos(math.radians(tolerance))
    points, faces = _geometry(obj, space == "world")
    selected = []
    for index, indices in enumerate(faces):
        verts = [points[i] for i in indices]
        origin = verts[0]
        area_vector = sum(((a - origin).cross(b - origin)
                           for a, b in zip(verts[1:], verts[2:])), Vector())
        normal = area_vector.normalized()
        if area_vector.length and normal.dot(axis) >= limit - 1e-7:
            selected.append({"id": index, "normal": list(normal), "area": area_vector.length / 2,
                             "center": list(sum(verts, Vector()) / len(verts))})
    return {"id": obj.get("b3d_id") or obj.name, "space": space,
            "face_ids": [item["id"] for item in selected], "faces": selected}


def _vertical(obj, other, gap):
    _require(obj != other, "物件不能放在自己上面。")
    points, faces = _geometry(obj)
    bounds = _bounds(points)
    origin = (Vector(bounds["min"]) + Vector(bounds["max"])) / 2
    origin.z = bounds["min"][2]
    support = BVHTree.FromPolygons(*_geometry(other))
    lift = Vector((0, 0, _EPSILON))
    hit, normal, index, _ = support.ray_cast(origin + lift, (0., 0., -1.))
    _require(hit is not None and normal.z > 0, "底部中心下方沒有可用的支撐面。")
    distance = origin.z - hit.z
    result = {"id": obj.get("b3d_id") or obj.name, "support": other.get("b3d_id") or other.name,
              "face_id": index, "contact": list(hit), "distance": max(0., distance)}
    if gap is None:
        return result
    _require(gap >= 0., "gap 不能為負值。")
    delta = Vector((0., 0., gap - distance))
    # 接觸面重合為有效，向上偏移極小的容差，再檢查其餘三角形交叉。
    candidate = BVHTree.FromPolygons([p + delta + lift for p in points], faces)
    _require(not candidate.overlap(support), "放置會穿透支撐物。")
    matrix = obj.matrix_world.copy()
    moved = matrix.copy()
    moved.translation += delta
    obj.matrix_world = moved
    bpy.context.view_layer.update()
    description = _description(obj)
    actual = description["bounds"]["min"][2] - hit.z
    if abs(actual - gap) > _EPSILON:
        obj.matrix_world = matrix
        bpy.context.view_layer.update()
        raise B3DError("EXECUTION_FAILED", "物件變換未能保持指定間距。")
    return {**result, **description, "gap": actual, "distance": max(0., actual)}


def execute(step, directory):
    op = step["operation"]
    params = step["parameters"]
    _require(op in COMMANDS, "未知的網格操作。")
    targets = step.get("targets") or []
    name = params.get("name") or (targets[0] if len(targets) == 1 else None)
    _require(isinstance(name, str) and name.strip(), "請指定非空物件名或物件 ID。")
    if op in ("mesh.cube", "mesh.data", "mesh.sphere", "mesh.cylinder"):
        return _description(_create(op, name, params))
    obj = _mesh(name)
    if op == "select.faces":
        return _select(obj, params)
    if op == "spatial.place":
        return _vertical(obj, _mesh(params.get("on")), _num(params.get("gap", 0.), "gap"))
    if op == "spatial.distance":
        return _vertical(obj, _mesh(params.get("other")), None)
    _bevel(obj, params)
    return _description(obj)
