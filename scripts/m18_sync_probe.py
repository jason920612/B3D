"""M18-A03 在隔離桌面操控已載入的 Blender 入口。"""
import json
from pathlib import Path
import sys
import time
import traceback

import bpy
from blender_channel import send


studio = bpy.app.driver_namespace["b3d_m18"]
windows = bpy.context.window_manager.windows
out = Path(sys.argv[sys.argv.index("--") + 1]).parent
deadline = time.monotonic() + 200


def exercise():
    assert windows and not bpy.app.background
    trace = dict(version=bpy.app.version_string, build=bpy.app.build_hash.decode(),
                 windows=len(windows), operations=[])
    send({"blender_bridge": str(studio.folder)}, "selection",
         {"world_id": "harbor", "resource_id": "A"})
    while not bpy.context.object or bpy.context.object.get("b3d_id") != "A":
        yield
    assert bpy.context.object.location.x == 2
    bpy.context.object.location.x = 1.5
    bpy.context.view_layer.update()
    for action in ("checkpoint", "plan", "apply"):
        assert "FINISHED" in bpy.ops.b3d.editor(action=action), studio.status
        yield
        assert studio.reply["success"], studio.reply
        trace["operations"].append(dict(action=action, reply=studio.reply))
    (out / "blender-trace.json").write_text(json.dumps(trace, indent=2), encoding="utf8")


probe = exercise()


def tick():
    try:
        if time.monotonic() > deadline:
            raise TimeoutError(studio.status)
        if not studio.job:
            with bpy.context.temp_override(window=windows[0]):
                next(probe)
        return .25
    except StopIteration:
        pass
    except Exception:
        (out / "probe-error.txt").write_text(traceback.format_exc(), encoding="utf8")
    bpy.ops.wm.quit_blender()


bpy.app.timers.register(tick, first_interval=1)
