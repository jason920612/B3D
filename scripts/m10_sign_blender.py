"""M10-A05　背景 Blender 只修改執行器本輪建立的港口標誌副本。"""
import json
import math
from pathlib import Path
import sys

import bpy


def box(name, position, size, color):
    bpy.ops.mesh.primitive_cube_add(size=1, location=position)
    obj = bpy.context.object
    obj.scale = size
    obj.name = name
    obj["b3d_id"] = name
    mat = bpy.data.materials.new(name + "Paint")
    mat.roughness = .5
    mat.diffuse_color = (*color, 1)
    mat["b3d_id"] = mat.name
    obj.data.materials.append(mat)


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    box("Post", (-11, 29.1, 1), (.1, .1, 2), (.2, .18, .12))
    box("PortSign", (-11, 29, 2), (2, .1, 1), (.9, .2, .01))
    box("Arrow", (-11.15, 28.92, 2), (1.1, .035, .12), (.92, .92, .88))
    for i, sign in enumerate((1, -1)):
        box("Tip" + str(i), (-10.55, 28.92, 2 + .14 * sign),
            (.46, .035, .12), (.92, .92, .88))
        bpy.context.object.rotation_euler.y = sign * math.pi / 4
    bpy.ops.object.camera_add(location=(-11, 25, 2), rotation=(math.pi / 2, 0, 0))
    camera = bpy.context.object
    camera["b3d_id"] = "SignCamera"
    camera.data.lens = 42
    bpy.context.scene.camera = camera


def main():
    stage, folder = sys.argv[sys.argv.index("--") + 1:]
    folder = Path(folder)
    dest = folder / (stage + ".blend")
    if dest.exists() or stage not in {"baseline", "repaint"}:
        raise ValueError(dest)
    if stage == "baseline":
        build()
    else:
        bpy.ops.wm.open_mainfile(filepath=str(folder / "baseline.blend"), use_scripts=False)
        bpy.data.objects["PortSign"].data.materials[0].diffuse_color = (.02, .65, .85, 1)
    bpy.ops.wm.save_as_mainfile(filepath=str(dest), check_existing=False)
    with (folder / (stage + ".json")).open("x", encoding="utf8") as output:
        json.dump(dict(blender=bpy.app.version_string, background=bpy.app.background,
                       color=list(bpy.data.objects["PortSign"].data.materials[0].diffuse_color)),
                  output, indent=2)


if __name__ == "__main__":
    main()
