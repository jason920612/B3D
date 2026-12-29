"""A04 僅供實機驗收。在測試用 Blender 的主執行緒檢查場景與編輯相機。"""

import json
from pathlib import Path
import sys
import time
import traceback

import bpy


def snapshot():
    scene = bpy.context.scene
    return {
        "background": bpy.app.background,
        "windows": len(bpy.context.window_manager.windows),
        "camera": scene.camera.data.ortho_scale,
        "buildings": {
            obj["b3d_id"]: {
                "facade": obj.material_slots[0].material.name,
                "scale": list(obj.scale)
            }
            for obj in scene.objects if "/homes/" in obj.get("b3d_id", "")
        }
    }


def start(out):
    end = time.monotonic() + 150
    previous = None

    def tick():
        nonlocal previous
        try:
            if (out / "stop").exists() or time.monotonic() >= end:
                bpy.ops.wm.quit_blender()
                return None
            edit = out / "camera.json"
            if edit.exists() and not (out / "edited").exists():
                bpy.context.scene.camera.data.ortho_scale = json.loads(edit.read_text("utf8"))
                (out / "edited").touch()
            current = snapshot()
            if current != previous:
                stage = out / "gui.tmp"
                stage.write_text(json.dumps(current), encoding="utf8")
                stage.replace(out / "gui.json")
                previous = current
        except PermissionError:
            # Windows 上讀者持有檔案期間延到下一次計時器更新。
            return .1
        except Exception:
            (out / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            return None
        return .1

    bpy.app.timers.register(tick, first_interval=.4)


if __name__ == "__main__":
    if bpy.app.background:
        target = Path(sys.argv[sys.argv.index("--") + 1])
        target.write_text(json.dumps(snapshot()), encoding="utf8")
    else:
        start(Path(sys.argv[sys.argv.index("--") + 1]).parent)
