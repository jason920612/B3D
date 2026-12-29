"""建立原生道路。嚴格區分動態函式庫與 Blender 核心節點。"""

import math
from pathlib import Path
from uuid import uuid4

from . import B3DError


NODE = "GeometryNodeB3DRoad"
OPERATOR = "mesh.b3d_road"


def available(bpy, identifier):
    if identifier == NODE:
        cls = getattr(bpy.types, NODE, None)
        return cls is not None and cls.is_registered_node_type()
    return ("b3d_road" in dir(bpy.ops.mesh)
            and Path(bpy.app.binary_path).with_name("b3d_road.dll").is_file())


def _value(value, field, lo, hi, integer=False):
    if type(value) not in ((int,) if integer else (float, int)) or not lo <= value <= hi:
        raise B3DError("INVALID_ARGUMENT", f"{field} 超出範圍或型別錯誤。",
                       {"field": field, "min": lo, "max": hi})
    return value


def _graph(bpy, name, p):
    lanes = _value(p.get("lanes", 2), "lanes", 1, 32, True)
    width = _value(p.get("lane_width", 3.5), "lane_width", 0.01, 100000)
    length = _value(p.get("length", 24), "length", 0.01, 100000)
    obj = bpy.data.objects.new(name, bpy.data.meshes.new(name))
    bpy.context.scene.collection.objects.link(obj)
    tree = bpy.data.node_groups.new(name + " Road", "GeometryNodeTree")
    for mode in ("INPUT", "OUTPUT"):
        tree.interface.new_socket(name="Geometry", in_out=mode, socket_type="NodeSocketGeometry")
    output = tree.nodes.new("NodeGroupOutput")
    output.location = (280, 0)
    node = tree.nodes.new(NODE)
    for key, value in (("Lanes", lanes), ("Lane Width", width), ("Length", length)):
        node.inputs[key].default_value = value
    tree.links.new(node.outputs["Mesh"], output.inputs["Geometry"])
    obj.modifiers.new("B3D Road", "NODES").node_group = tree
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    return obj, {"node_group": tree.name, "lanes": lanes, "lane_width": width,
                 "width": lanes * width, "length": length}


def _operator(bpy, name, p):
    values = {"width": _value(p.get("width", 6), "width", .001, 100000),
              "length": _value(p.get("length", 10), "length", .001, 100000),
              "segments": _value(p.get("segments", 4), "segments", 1, 65536, True),
              "bend": _value(p.get("bend", 0), "bend", -100000, 100000)}
    op = bpy.ops.mesh.b3d_road
    if not op.poll():
        raise B3DError("CAPABILITY_UNAVAILABLE", "道路操作器需要物件模式與可寫入的集合。")
    if "FINISHED" not in op("EXEC_DEFAULT", **values):
        raise B3DError("EXECUTION_FAILED", "原生道路操作器未完成。")
    obj = bpy.context.view_layer.objects.active
    obj.name = name
    return obj, {**values, "bend_gain": obj["b3d_bend_gain"]}


def execute(step, directory):
    import bpy
    p = step["parameters"]
    name = p["name"]
    if not isinstance(name, str) or not name.strip() or "\0" in name or len(name.encode()) > 63:
        raise B3DError("INVALID_ARGUMENT", "請提供有效的物件名稱。")
    identifier = NODE if step["operation"] == "geometry.road" else OPERATOR
    if not available(bpy, identifier):
        raise B3DError("CAPABILITY_UNAVAILABLE", f"場景鎖定的引擎未提供 {identifier}。",
                       {"identifier": identifier, "operation": step["operation"]})
    if any(o.name == name or o.get("b3d_id") == name for o in bpy.data.objects):
        raise B3DError("INVALID_ARGUMENT", "道路物件名稱已存在。", {"name": name})
    location = p.get("location", [0, 0, 0])
    if not isinstance(location, list) or len(location) != 3:
        raise B3DError("INVALID_ARGUMENT", "location 需指定 XYZ。")
    location = [_value(x, "location", -1e20, 1e20) for x in location]
    obj, result = (_graph if identifier == NODE else _operator)(bpy, name, p)
    obj["b3d_id"] = "obj_" + uuid4().hex
    obj.location = location
    bpy.context.view_layer.update()
    evaluated = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = evaluated.to_mesh()
    try:
        count = result.get("lanes", result.get("segments"))
        area = sum(face.area for face in mesh.polygons)
        if (len(mesh.polygons) != count or len(mesh.vertices) != 2 * (count + 1)
                or not math.isfinite(area) or area <= 0):
            raise B3DError("EXECUTION_FAILED", "原生道路求值未取得預期的幾何。")
        return dict(result, id=obj["b3d_id"], name=obj.name, native=identifier,
                    location=list(obj.location), dimensions=list(evaluated.dimensions),
                    vertices=len(mesh.vertices), faces=len(mesh.polygons), area=area)
    finally:
        evaluated.to_mesh_clear()
