"""只在驗收的互動程序驅動 Blender 操作，無外部任意命令入口。"""
import json
from pathlib import Path
import sys
import time
import traceback

import bpy


folder = Path(sys.argv[sys.argv.index("--") + 1]).parent
deadline = time.monotonic() + 250
stage = 0


def snapshot(label):
    lamp = bpy.context.scene.objects["Beacon_Lamp"]
    data = dict(engine=bpy.app.version_string, background=bpy.app.background,
                windows=len(bpy.context.window_manager.windows), id=lamp["b3d_id"],
                position=list(lamp.location), color=list(lamp.material_slots[0].material.diffuse_color))
    tmp = folder / "sample.tmp"
    tmp.write_text(json.dumps(data), encoding="utf8")
    tmp.replace(folder / (label + ".json"))


def tick():
    global stage
    try:
        if (folder / "stop").exists() or time.monotonic() > deadline:
            bpy.ops.wm.quit_blender()
            return
        state = json.loads((folder / "status.json").read_text(encoding="utf8"))
        if state["status"] == "failed":
            raise RuntimeError(state)
        if state["status"] != "ready":
            return .2
        window = bpy.context.window_manager.windows[0]
        with bpy.context.temp_override(window=window):
            lamp = window.scene.objects["Beacon_Lamp"]
            if stage == 0:
                for area in window.screen.areas:
                    if area.type == "VIEW_3D":
                        space = area.spaces.active
                        space.region_3d.view_perspective = "CAMERA"
                        space.region_3d.view_camera_zoom = 15
                        space.shading.color_type = "MATERIAL"
                        space.overlay.show_overlays = False
                        area.tag_redraw()
                bpy.context.window_manager.m8_entity = lamp["b3d_id"]
                bpy.ops.b3d.m8(action="select")
                if bpy.context.view_layer.objects.active != lamp:
                    raise ValueError("永久 ID 定位失敗。")
                snapshot("before")
                stage = 1
            elif stage == 1 and (folder / "move").exists():
                lamp.location.x += .125
                bpy.ops.b3d.m8(action="propose")
                stage = 2
            elif stage in {2, 5} and state["proposal_id"]:
                bpy.ops.b3d.m8(action="commit")
                stage += 1
            elif stage == 3 and not state["proposal_id"] and not state["changes"]:
                snapshot("moved")
                stage = 4
            elif stage == 4 and (folder / "paint").exists():
                bpy.ops.b3d.m8(action="local_color")
                mat = lamp.material_slots[0].material
                mat.diffuse_color = (.025, .95, .22, 1)
                if mat.use_nodes:
                    node = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
                    node.inputs["Base Color"].default_value = mat.diffuse_color
                bpy.ops.b3d.m8(action="propose")
                stage = 5
            elif stage == 6 and not state["proposal_id"] and not state["changes"]:
                if "FINISHED" not in bpy.ops.screen.screenshot(filepath=str(folder / "window.png")):
                    raise ValueError("擷取視窗失敗。")
                snapshot("after")
                stage = 7
    except Exception:
        (folder / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
        bpy.ops.wm.quit_blender()
        return
    return .15


bpy.app.timers.register(tick, first_interval=.75)
