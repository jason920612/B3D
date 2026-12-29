"""Blender background acceptance for the native GeometryNodeB3DRoad type."""
import json
import math
from pathlib import Path
import sys

import bpy


NODE = "GeometryNodeB3DRoad"


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def build_graph():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    road = bpy.data.objects.new("B3D Road", bpy.data.meshes.new("Empty input"))
    bpy.context.scene.collection.objects.link(road)
    tree = bpy.data.node_groups.new("B3D Road Geometry", "GeometryNodeTree")
    tree.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    tree.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
    output = tree.nodes.new("NodeGroupOutput")
    output.location = (250, 0)
    node = tree.nodes.new(NODE)
    node.inputs["Lanes"].default_value = 3
    node.inputs["Lane Width"].default_value = 3.5
    node.inputs["Length"].default_value = 24.0
    tree.links.new(node.outputs["Mesh"], output.inputs["Geometry"])
    road.modifiers.new("B3D Road", "NODES").node_group = tree
    bpy.context.view_layer.objects.active = road
    road.select_set(True)


def check(road, count):
    bpy.context.view_layer.update()
    obj = road.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = obj.to_mesh()
    try:
        require(len(mesh.vertices) == 2 * (count + 1), "unexpected road vertex count")
        require(len(mesh.polygons) == count, "unexpected lane count")
        expected_x = [(i - count / 2) * 3.5 for i in range(count + 1)]
        actual = sorted(tuple(v.co) for v in mesh.vertices)
        expected = [(x, y, 0.0) for x in expected_x for y in (-12.0, 12.0)]
        require(all(math.dist(a, b) < 1e-5 for a, b in zip(actual, expected)),
                "road vertex coordinates differ from expected lane edges")
        for face in mesh.polygons:
            require(len(face.vertices) == 4 and math.isclose(face.area, 84.0, abs_tol=1e-4),
                    "expected one 3.5 x 24 m quad per lane")
        return {"vertices": len(mesh.vertices), "faces": len(mesh.polygons),
                "width": actual[-1][0] - actual[0][0],
                "length": max(v[1] for v in actual) - min(v[1] for v in actual),
                "area": sum(p.area for p in mesh.polygons)}
    finally:
        obj.to_mesh_clear()


def main(action, folder):
    require(action in ("create", "reopen", "discover"), "invalid action")
    folder = Path(folder).resolve()
    folder.mkdir(parents=True, exist_ok=True)
    blend = folder / "road.blend"
    report = folder / (action + ".json")
    require(not report.exists(), "use a fresh report path")
    node_cls = getattr(bpy.types, NODE, None)
    available = node_cls is not None and node_cls.is_registered_node_type()
    result = {"ok": True, "action": action, "node": NODE, "available": available,
              "version": ".".join(map(str, bpy.app.version)),
              "build_hash": bpy.app.build_hash.decode("ascii", "replace")}
    if action != "discover":
        require(available, "native road node is missing")
        if action == "create":
            require(not blend.exists(), "refusing to overwrite road.blend")
            build_graph()
        else:
            require("FINISHED" in bpy.ops.wm.open_mainfile(filepath=str(blend),
                                                            load_ui=False, use_scripts=False),
                    "could not reopen road.blend")
        road = bpy.data.objects["B3D Road"]
        tree = road.modifiers["B3D Road"].node_group
        node, = [n for n in tree.nodes if n.bl_idname == NODE]
        require(node.inputs["Lanes"].default_value == 3, "lane input lost")
        result["mesh"] = check(road, 3)
        node.inputs["Lanes"].default_value = 4
        result["updated_mesh"] = check(road, 4)
        node.inputs["Lanes"].default_value = 3
        require(check(road, 3) == result["mesh"], "road did not round-trip")
        if action == "create":
            require("FINISHED" in bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True),
                    "save failed")
        result["blend"] = str(blend)
    with report.open("x", encoding="utf-8") as f:
        json.dump(result, f, indent=2)
    print(json.dumps(result))


main(*sys.argv[sys.argv.index("--") + 1:])
