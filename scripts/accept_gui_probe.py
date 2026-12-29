"""只在 A02 的獨立 Blender 程序讀取實際場景和擷取測試視窗。"""
import json
import sys
import time
import traceback
from pathlib import Path

import bpy

out = Path(sys.argv[sys.argv.index("--") + 1]).parent


def snapshot():
    bpy.context.view_layer.update()
    return {
        "engine": bpy.app.binary_path,
        "background": bpy.app.background,
        "windows": len(bpy.context.window_manager.windows),
        "houses": {
            obj["b3d_id"]: {"dimensions": list(obj.dimensions), "location": list(obj.location)}
            for obj in bpy.context.scene.objects if "/homes/" in obj.get("b3d_id", "")
        },
    }


def write(name, data):
    temp = out / "sample.tmp"
    temp.write_text(json.dumps(data), encoding="utf-8")
    temp.replace(out / name)


if bpy.app.background:
    write("reopened.json", snapshot())
else:
    deadline = time.monotonic() + 100
    step = 0

    def tick():
        global step
        if (out / "stop").exists() or time.monotonic() > deadline:
            bpy.ops.wm.quit_blender()
            return None
        try:
            window = bpy.context.window_manager.windows[0]
            if step == 0:
                for area in window.screen.areas:
                    if area.type == "VIEW_3D":
                        area.spaces.active.region_3d.view_perspective = "CAMERA"
                        area.spaces.active.region_3d.view_camera_zoom = 15
                        area.spaces.active.shading.color_type = "MATERIAL"
                        area.spaces.active.overlay.show_overlays = False
                        area.tag_redraw()
                step = 1
                return 1
            if step == 1:
                write("before.json", snapshot())
                step = 2
            if step == 2 and (out / "capture").exists():
                step = 3
                return 1
            if step == 3:
                with bpy.context.temp_override(window=window):
                    if "FINISHED" not in bpy.ops.screen.screenshot(filepath=str(out / "window.png")):
                        raise RuntimeError("Blender 無法擷取測試視窗")
                write("after.json", snapshot())
                step = 4
        except Exception:
            (out / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            bpy.ops.wm.quit_blender()
            return None
        return .15

    bpy.app.timers.register(tick, first_interval=.5)
