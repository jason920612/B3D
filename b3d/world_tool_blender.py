"""獨立裝配已經規劃並驗證的網格。套件中的任何字串都不會當作程式執行。"""
import json
from pathlib import Path
import runpy
import sys

import bpy


if __name__ == "__main__":
    op, source, output = sys.argv[sys.argv.index("--") + 1:]
    model = json.loads(Path(source).read_text(encoding="utf-8"))
    folder = Path(__file__).parent
    city = runpy.run_path(str(folder / "blender_scene.py"))
    city["build"](model, str(folder / "base.blend"))
    if op == "build_with_tools_assets":
        runpy.run_path(str(folder / "blender_assets.py"))["apply"](model["bindings"])
    collection = bpy.data.collections.new("World tools")
    bpy.context.scene.collection.children.link(collection)
    for node in model["world_tools"]:
        geom = node["mesh"]
        mesh = bpy.data.meshes.new(node["id"])
        mesh.from_pydata(geom["vertices"], [], geom["faces"])
        if mesh.validate() or not mesh.polygons:
            raise ValueError("Invalid generated mesh: " + node["id"])
        mesh.update()
        mesh.materials.append(city["material"](node["id"], node["color"][1:]))
        obj = bpy.data.objects.new(node["id"], mesh)
        collection.objects.link(obj)
        obj["b3d_id"] = obj["b3d_world_tool"] = node["id"]
        obj["b3d_source"] = json.dumps({k: v for k, v in node.items() if k != "mesh"}, sort_keys=True)
    bpy.context.view_layer.update()
    city["frame_camera"](bpy.context.scene, "perspective")
    bpy.ops.wm.save_as_mainfile(filepath=output, compress=True)
