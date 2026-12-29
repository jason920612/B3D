"""Blender-only probe. Only the bake mode saves a new, explicitly requested file."""
from __future__ import annotations

import json
import math
from pathlib import Path
import sys

import bpy

ROAD = "GeometryNodeB3DRoad"


def node_types():
    trees = list(bpy.data.node_groups)
    for blocks in (bpy.data.scenes, bpy.data.worlds, bpy.data.materials,
                   bpy.data.lights, bpy.data.textures):
        trees.extend(t for item in blocks if (t := getattr(item, "node_tree", None)))
    return sorted({node.bl_idname for tree in trees for node in tree.nodes})


def roads():
    """Only a stand-alone static B3D Road modifier can be lowered without side effects."""
    trees = [t for t in bpy.data.node_groups if any(n.bl_idname == ROAD for n in t.nodes)]
    if not trees:
        return []
    uses = []
    for tree in trees:
        nodes = [n for n in tree.nodes if n.bl_idname == ROAD]
        if (tree.library or tree.animation_data or len(nodes) != 1 or len(tree.nodes) != 2
                or len(tree.links) != 1 or tree.links[0].from_node != nodes[0]
                or tree.links[0].to_node.bl_idname != "NodeGroupOutput"):
            return []
        refs = [(o, m) for o in bpy.context.scene.objects for m in o.modifiers
                if m.type == "NODES" and m.node_group == tree]
        if not refs or tree.users != len(refs):
            return []
        for obj, mod in refs:
            if (obj.type != "MESH" or obj.library or obj.data.library
                    or len(obj.modifiers) != 1 or not mod.show_viewport or not mod.show_render
                    or obj.data.shape_keys or len(obj.data.vertices)):
                return []
            uses.append((obj, mod, tree, nodes[0]))
    return uses


def describe(obj, depsgraph):
    ev = obj.evaluated_get(depsgraph)
    data = dict(id=obj.get("b3d_id"), name=obj.name, type=obj.type,
                identities={k: obj[k] for k in ("street_id", "resident_id", "resident_ids", "track_ids")
                            if k in obj},
                dimensions=list(ev.dimensions), matrix=[x for r in ev.matrix_world for x in r],
                materials=[s.material.name if s.material else None for s in ev.material_slots])
    if ev.type == "MESH":
        mesh = ev.data
        data.update(vertices=len(mesh.vertices), edges=len(mesh.edges), faces=len(mesh.polygons),
                    area=math.fsum(f.area for f in mesh.polygons))
    return data


def measure():
    bpy.context.view_layer.update()
    scene = bpy.context.scene
    graph = bpy.context.evaluated_depsgraph_get()
    dependencies = sorted(set(bpy.utils.blend_paths(absolute=True, packed=False)) - {""})
    return dict(nodes=node_types(), road_objects=[o.name for o, *_ in roads()],
                provenance={o.name: o["b3d_bake_provenance"] for o in scene.objects
                            if isinstance(o.get("b3d_bake_provenance"), str)},
                objects=[describe(o, graph) for o in sorted(scene.objects, key=lambda i: i.name)],
                files=dependencies, missing_files=[f for f in dependencies if not Path(f).is_file()],
                camera=scene.camera.name if scene.camera else None, unit=scene.unit_settings.system,
                renderer=scene.render.engine,
                scale=scene.unit_settings.scale_length, frame=scene.frame_current,
                start=scene.frame_start, end=scene.frame_end,
                fps=scene.render.fps / scene.render.fps_base)


def bake(request):
    refs = roads()
    if not refs:
        raise ValueError("No stand-alone static B3D Road modifiers to bake")
    dest = Path(request["output"])
    if dest.exists():
        raise FileExistsError(dest)
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    candidates = []
    for obj, mod, tree, node in refs:
        mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(graph), depsgraph=graph,
                                               preserve_all_data_layers=True)
        values = {s.name: s.default_value for s in node.inputs}
        if len(mesh.polygons) != values["Lanes"]:
            raise ValueError("Unexpected lane count")
        candidates.append((obj, mod, mesh, tree.name, values))
    for obj, mod, mesh, group, values in candidates:
        obj.modifiers.remove(mod)
        obj.data = mesh
        obj["b3d_bake_provenance"] = json.dumps(
            dict(node=ROAD, group=group, inputs=values, **request["provenance"]), sort_keys=True)
    for tree in {t for _, _, t, _ in refs}:
        if tree.users:
            raise ValueError("Road graph still referenced")
        bpy.data.node_groups.remove(tree)
    bpy.context.view_layer.update()
    if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True, copy=True):
        raise ValueError("Save failed")
    return dict(baked=[o.name for o, *_ in refs])


def main():
    cfg, out = sys.argv[sys.argv.index("--") + 1:]
    request = json.loads(Path(cfg).read_text("utf-8"))
    result = dict(version=".".join(map(str, bpy.app.version)),
                  build_hash=bpy.app.build_hash.decode("ascii", "replace"))
    if request["action"] == "capabilities":
        result["nodes"] = [name for name in request["nodes"]
                           if (cls := getattr(bpy.types, name, None)) is not None
                           and issubclass(cls, bpy.types.Node) and cls.is_registered_node_type()]
        result["road_node"] = hasattr(bpy.types, ROAD)
        try:
            # Only the empty factory scene is mutated here, never a user file.
            bpy.context.scene.render.engine = request["renderer"]
            result["supports_renderer"] = bpy.context.scene.render.engine == request["renderer"]
        except (TypeError, ValueError):
            result["supports_renderer"] = False
    else:
        path = Path(request["blend"]).resolve()
        if ("FINISHED" not in bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
                or Path(bpy.data.filepath).resolve() != path):
            raise ValueError("Failed to load requested source")
        result.update(bake(request) if request["action"] == "bake" else measure())
    with Path(out).open("x", encoding="utf-8") as f:
        json.dump(result, f, allow_nan=False)


if __name__ == "__main__":
    main()
