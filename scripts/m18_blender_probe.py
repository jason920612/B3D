"""僅由 check_m18_blender.py 在隔離測試桌面啟動。"""
import json
from pathlib import Path
import sys
import time
import traceback

import bpy
from blender_channel import send
from game.editor.blender import PANELS


out = Path(sys.argv[sys.argv.index("--") + 1]).parent
studio = bpy.app.driver_namespace["b3d_m18"]
wm = bpy.context.window_manager
trace = dict(build=bpy.app.build_hash.decode(), version=bpy.app.version_string,
             background=bpy.app.background, windows=len(wm.windows),
             actions=len(studio.actions), panels={}, positions=[], operations=[])
deadline = time.monotonic() + 190


def run():
    def click(action):
        assert "FINISHED" in bpy.ops.b3d.editor(action=action), studio.status
        trace["operations"].append(action)
        if not action.startswith("game."):
            (out / "phase.txt").write_text(action, encoding="utf8")

    assert hasattr(bpy.types, "B3D_PT_editor")
    if not bpy.app.background:
        area = next(a for a in wm.windows[0].screen.areas if a.type == "VIEW_3D")
        region = next(r for r in area.regions if r.type == "WINDOW")
        sidebar = next(r for r in area.regions if r.type == "UI")
        space = area.spaces.active
        space.shading.color_type = "MATERIAL"
        space.overlay.show_overlays = False
        from mathutils import Euler
        space.region_3d.view_rotation = Euler((1.24, 0, .36)).to_quaternion()
        space.region_3d.view_location = (2.6,0,1.7)
        space.region_3d.view_distance = 11
        trace["active_panel"] = getattr(sidebar, "active_panel_category", None)
    for key, title in PANELS:
        wm.ge_panel = key
        names = [n for n, item in studio.actions.items() if key in item["panels"]]
        trace["panels"][key] = names
        for name in names:
            click(name)
            assert wm.ge_action == name
    wm.ge_panel = "level"
    click("game.editor.scene")
    if not bpy.app.background:
        click("copy")
        assert json.loads(wm.clipboard)["operation"] == "game.editor.scene"
    click("run")
    yield
    assert studio.reply["success"], studio.reply
    send({"blender_bridge": str(studio.folder)}, "selection", {"world_id": "harbor", "resource_id": "A"})
    yield
    assert bpy.context.object["b3d_id"] == "A"
    bpy.context.object.location.x = 1.5
    bpy.context.view_layer.update()
    for key in ("checkpoint", "inspect", "plan", "apply", "undo", "redo"):
        click(key)
        yield
        assert studio.reply["success"], studio.reply
        if key == "inspect":
            items = studio.reply["result"]["items"]
            assert [item["change_count"] for item in items] == [1, 0], items
        if key in {"apply", "undo", "redo"}:
            trace["positions"].append(studio.client.scene("harbor")["nodes"]["A"]["matrix"][3])
        if key == "plan" and not bpy.app.background:
            if trace["active_panel"] != "B3D":
                with bpy.context.temp_override(area=area, region=region):
                    bpy.ops.wm.call_panel(name="B3D_PT_editor", keep_open=True)
                yield
            bpy.ops.screen.screenshot(filepath=str(out / "panel.png"))
    # 同一個欄位出現遠端提交時，確認本機解決提案不會自動覆寫。
    revision = studio.revisions["harbor"]
    change = dict(world_id="harbor", resource_id="A", field="position", layer="override", value=[1.75, 0, 1.6])
    plan = studio.client.run("game.editor.plan", ["harbor"], {"changes": [change]}, revision)
    assert plan["success"], plan
    remote = studio.client.run("game.editor.apply", ["harbor"], {"plan_id": plan["result"]["plan_id"]}, revision)
    assert remote["success"], remote
    bpy.context.object.location.x = 1.25
    bpy.context.view_layer.update()
    click("plan")
    yield
    assert studio.conflict, studio.reply
    trace["conflict"] = studio.conflict[1]["conflicts"][0]
    manual = json.loads(wm.ge_manual)
    manual[0]["value"] = [1.5, 0, 1.6]
    wm.ge_manual = json.dumps(manual)
    click("manual")
    yield
    assert studio.resolved, studio.reply
    assert studio.client.scene("harbor")["nodes"]["A"]["matrix"][3] == 1.75
    click("commit_resolved")
    yield
    assert studio.reply["success"] and not studio.resolved, studio.reply
    (out / "trace.json").write_text(json.dumps(trace, ensure_ascii=False, indent=2), encoding="utf8")


probe = run()


def drive():
    try:
        if time.monotonic() > deadline:
            raise TimeoutError(studio.status)
        if not studio.job:
            with bpy.context.temp_override(window=wm.windows[0]):
                next(probe)
        return .3
    except StopIteration:
        pass
    except Exception:
        (out / "probe-error.txt").write_text(traceback.format_exc(), encoding="utf8")
    bpy.ops.wm.quit_blender()


if bpy.app.background:
    for _ in probe:
        while studio.job:
            if time.monotonic() > deadline:
                raise TimeoutError(studio.status)
            time.sleep(.1)
            studio.tick()
        studio.tick()
else:
    bpy.app.timers.register(drive, first_interval=.75)
