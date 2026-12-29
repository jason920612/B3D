"""B3D 遊戲工作區。可從 M8 已連線的原生副本或 game.editor.open 進入。"""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp

import bpy
from mathutils import Matrix

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
if str(HERE.parents[1]) not in sys.path:
    sys.path.insert(0, str(HERE.parents[1]))
from blender_channel import write
from client import Client

PANELS = list(zip(
    "project assets level terrain procedural prefab material lighting physics effects "
    "animation cinematic gameplay ui audio navigation play profile".split(),
    "專案 資產 關卡 地形 生成 預製件 材質 燈光 物理 特效 動畫 過場 玩法 介面 音訊 導航 試玩 效能".split(),
))
PANEL_ITEMS = [(key, title, key) for key, title in PANELS]
studio = None


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def entity(obj):
    return obj.get("b3d_id") or "object:" + obj.name


def ids(value):
    return list(dict.fromkeys(v.strip() for v in value.split(",") if v.strip()))


def mapped_scene(world, asset):
    """把 M8 已讀出的中介網格放入全新的 Blender 場景，不載入外部腳本。"""
    scene = bpy.data.scenes.new("B3D · " + world)
    scene["b3d_world"] = world
    meshes, materials, objects = {}, {}, {}
    for key, src in asset.get("materials", {}).items():
        mat = materials[key] = bpy.data.materials.new(src.get("name") or key)
        mat["b3d_id"] = key
        mat.diffuse_color = src.get("base_color", [0.6, 0.64, 0.7, 1])
        mat.metallic = src.get("metallic", 0)
        mat.roughness = src.get("roughness", 0.5)
    for key, src in asset.get("meshes", {}).items():
        mesh = meshes[key] = bpy.data.meshes.new(key)
        index = src.get("indices", [])
        mesh.from_pydata(src.get("positions", []), [], [index[i:i+3] for i in range(0, len(index), 3)])
        mesh.update()
    for key, node in asset.get("nodes", {}).items():
        data = meshes.get(node.get("mesh"))
        if node.get("light"):
            light = node["light"]
            data = bpy.data.lights.new(key, light.get("type", "POINT"))
            data.energy = light.get("energy", 10)
            data.color = light.get("color", [1, 1, 1])
        elif node.get("camera"):
            data = bpy.data.cameras.new(key)
            data.lens = node["camera"].get("lens", 50)
        obj = objects[key] = bpy.data.objects.new(node.get("name") or key, data)
        obj["b3d_id"] = key
        obj["b3d_components"] = compact(node.get("components", {}))
        obj.hide_render = not node.get("visible", True)
        scene.collection.objects.link(obj)
        if obj.type == "MESH":
            for i, material in enumerate(node.get("materials", [])):
                if i >= len(data.materials):
                    data.materials.append(materials.get(material))
                obj.material_slots[i].link = "OBJECT"
                obj.material_slots[i].material = materials.get(material)
            for face, slot in zip(data.polygons, asset["meshes"][node["mesh"]].get("slots", [])):
                face.material_index = slot
    for key, obj in objects.items():
        node = asset["nodes"][key]
        obj.parent = objects.get(node.get("parent"))
        if matrix := node.get("matrix"):
            obj.matrix_basis = Matrix([matrix[i:i+4] for i in range(0, 16, 4)])
    return scene


def unsafe():
    wm = bpy.context.window_manager
    return (bpy.context.mode != "OBJECT" or wm.is_interface_locked or
            any(op.bl_idname.startswith("TRANSFORM_OT_")
                for window in wm.windows for op in window.modal_operators))


def preview(scene, changes):
    """只還原可安全配對的視口欄位。未配對資料保留在原草稿。"""
    objects = {entity(obj): obj for obj in scene.objects}
    missing = []
    for change in changes:
        key, field = change.get("resource_id"), change.get("field")
        obj = objects.get(key)
        value = change.get("value")
        try:
            if not obj:
                raise ValueError(key)
            if field in {"position", "transform.local.translation_m"}:
                obj.location = [x / scene.unit_settings.scale_length for x in value]
            elif field == "matrix":
                matrix = Matrix([value[i:i+4] for i in range(0, 16, 4)])
                matrix.translation /= scene.unit_settings.scale_length
                obj.matrix_basis = matrix
            elif field == "visible":
                obj.hide_render = not value
            elif field == "base_color" and obj.active_material:
                slot = obj.material_slots[obj.active_material_index]
                local = slot.material.copy()
                local.diffuse_color = value
                slot.link = "OBJECT"
                slot.material = local
            elif field == "parent":
                obj.parent = objects[value] if value else None
            else:
                raise ValueError(field)
        except (KeyError, ValueError, TypeError, RuntimeError):
            missing.append((key, field))
    return missing


class Studio:
    def __init__(self, config, session=None):
        self.session = session
        self.client = Client(config)
        config.setdefault("actions", self.client.actions)
        self.actions = {a["operation"]: a for a in self.client.actions}
        self.folder = Path(mkdtemp(prefix="b3d-m18-"))
        self.job = None
        self.status = "就緒"
        self.reply = {}
        self.drawn_actions = None
        self.last = ""
        self.plan = None
        self.conflict = self.resolved = None
        self.recovered = {}
        self.recovered_plan = False
        self.worlds = {}
        self.pending = 0
        self.revision = config.get("revision") or ""
        self.revisions = {}
        self.mounts = {}
        self.sources = {}
        if session:
            self.sources[session.target] = session.fields
        else:
            for world in config["targets"]:
                asset = self.client.scene(world)
                if not asset:
                    raise ValueError("無法載入世界 · " + world)
                self.revisions[world] = asset["revision"]
                self.mounts[world] = asset["scene_id"]
                if config.get("blend_file"):
                    keys = set(asset["nodes"])
                    scenes = [s for s in bpy.data.scenes if keys and keys == set(map(entity, s.objects))]
                    if len(scenes) != 1 or scenes[0].name in self.worlds.values():
                        raise ValueError("原生副本無法唯一配對世界 " + world)
                    scene = scenes[0]
                    scene["b3d_world"] = world
                else:
                    scene = mapped_scene(world, asset)
                self.worlds[world] = scene.name
                self.sources[world] = asset.get("nodes", {})
            bpy.context.window.scene = bpy.data.scenes[next(iter(self.worlds.values()))]
            for state in config.get("recovered", []):
                world = state["world_id"]
                self.revisions[world] = state["revision"]
                self.recovered[world] = state["changes"]
                scene = bpy.data.scenes[self.worlds[world]]
                missing = preview(scene, state["changes"])
                self.status = f"已復原 {len(state['changes'])} 筆 · {len(missing)} 筆無視口預覽"
                self.reply = {"draft": state, "unmapped": missing}
                self.last = "game.editor.recover"
            bpy.context.view_layer.update()

    def world(self, ctx):
        if self.session:
            if ctx.scene != self.session.scene:
                raise ValueError("請切回已配對的 M8 場景")
            return ctx.window_manager.m8_world
        for world, name in self.worlds.items():
            if ctx.scene.name == name and ctx.scene.get("b3d_world") == world:
                return world
        raise ValueError("此場景未配對")

    def selection(self, ctx):
        world = self.world(ctx)
        source = self.session.fields if self.session else self.sources[world]
        objects = [o for o in ctx.selected_objects if entity(o) in source]
        if not objects:
            raise ValueError("請選取已配對物件")
        if len(objects) != len(ctx.selected_objects) or len(set(map(entity, objects))) != len(objects):
            raise ValueError("選取包含未配對物件或重複 ID")
        keys = set(map(entity, objects))
        if sum(entity(obj) in keys for obj in ctx.scene.objects) != len(keys):
            raise ValueError("場景有重複永久 ID，請重新配對")
        return world, objects

    def changes(self, ctx):
        world, objects = self.selection(ctx)
        wm = ctx.window_manager
        field = wm.ge_field
        edits = []
        for obj in objects:
            if field in {"position", "matrix"}:
                mat = obj.matrix_local.copy()
                mat.translation *= ctx.scene.unit_settings.scale_length
                value = list(mat.translation) if field == "position" else [v for row in mat for v in row]
            elif field == "visible":
                value = not obj.hide_render
            else:
                value = json.loads(wm.ge_value)
            edit = dict(world_id=world, resource_id=entity(obj), field=field, layer="override", value=value)
            if self.session:
                edit["scene_id"] = self.session.target
            else:
                edit["scene_id"] = self.mounts[world]
            edits.append(edit)
        return edits

    def receive(self, event):
        data = event["data"]
        if event["event"] == "error":
            self.status = "錯誤 · " + str(data["message"])
        elif event["event"] == "selection":
            ctx = bpy.context
            world = data["world_id"]
            if self.session:
                if self.world(ctx) != world:
                    raise ValueError("附屬視窗的世界不符")
            else:
                ctx.window.scene = bpy.data.scenes[self.worlds[world]]
            matches = [o for o in ctx.view_layer.objects if entity(o) == data["resource_id"]]
            if len(matches) != 1:
                raise ValueError("未找到唯一的配對物件")
            for obj in ctx.selected_objects:
                obj.select_set(False)
            matches[0].select_set(True)
            ctx.view_layer.objects.active = matches[0]
            self.status = "已定位 · " + data["resource_id"]

    def launch(self, wm):
        config = dict(self.client.config, panel=wm.ge_panel, blender_bridge=str(self.folder))
        config.pop("ready", None)
        path = self.folder / "desktop.json"
        write(path, config)
        subprocess.Popen([config["python"], str(HERE / "desktop.py"), str(path)],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.status = "已啟動附屬視窗"

    def start(self, operation, targets, params, base=None):
        if self.job:
            raise ValueError("前一筆請求仍在執行")
        if operation not in {"checkpoint", "game.editor.attach"} and operation not in self.actions:
            raise ValueError("未登錄動作")
        folder = Path(mkdtemp(dir=self.folder))
        payload = dict(config=self.client.config, job=operation, args=[operation, targets, params, base])
        if operation == "checkpoint":
            payload["changes"] = params["changes"]
        write(folder / "input.json", payload)
        with (folder / "worker.log").open("wb") as log:
            child = subprocess.Popen([self.client.config["python"], str(HERE / "blender_channel.py"), str(folder)],
                                     stdout=log, stderr=subprocess.STDOUT,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.job = (child, folder, payload)
        self.status = "執行中 · " + operation

    def finish(self, wm):
        child, folder, payload = self.job
        if child.poll() is None:
            return
        self.job = None
        if child.returncode:
            raise ValueError("執行失敗 · " + str(folder / "worker.log"))
        output = json.loads((folder / "output.json").read_text(encoding="utf8"))
        self.reply = reply = output["reply"]
        operation, targets, parameters, base = payload["args"]
        self.last = operation
        result = reply.get("result", {})
        if not reply.get("success"):
            err = reply.get("error", {})
            self.status = str(err.get("code", "失敗")) + " · " + str(err.get("message"))
            details = err.get("details", {})
            if details.get("conflict_id") and len(targets) == 1:
                scene = (self.session.target if self.session else self.mounts.get(targets[0], targets[0]))
                if items := details.get("items"):
                    scene = items[0].get("scene_id", scene)
                self.conflict = scene, details
                self.plan = self.resolved = None
                wm.ge_manual = compact([dict(entity_id=c["entity_id"], field=c["field"], value=c["proposed"])
                                        for c in details["conflicts"]])
            return
        self.status = "完成 · " + operation
        config = result.get("config") if operation == "game.editor.attach" else output.get("config")
        if config and operation == "game.editor.attach":
            # 重新連接工作副本時保留本機傳輸設定，避免更換執行檔或中斷稽核記錄。
            config = dict(config, **{key: self.client.config[key] for key in ("surface", "journal", "python")
                                    if key in self.client.config})
            self.client = Client(config)
            self.actions = {a["operation"]: a for a in self.client.actions}
            config.setdefault("actions", self.client.actions)
            self.revision = config.get("revision") or self.revision
        items = result.get("items", [])
        first = items[0] if items else {}
        if operation == "game.edit.resolve" and first.get("proposal_id"):
            self.conflict = None
            self.resolved = targets, first
        if operation == "game.edit.sync" and self.resolved and parameters.get("proposal_id") == self.resolved[1]["proposal_id"]:
            self.resolved = None
            wm.ge_edit = first.get("transaction_id", "")
            world = next((w for w,s in self.mounts.items() if s == targets[0]), None)
            if self.session:
                world = self.client.config["targets"][0]
            if world:
                self.revisions[world] = self.revision = first["revision"]
        if operation == "game.editor.plan":
            plan = result.get("plan_id") or first.get("plan_id")
            self.plan = (plan, targets, base, parameters["changes"]) if plan else None
        if operation in {"game.editor.apply", "game.editor.undo", "game.editor.redo"}:
            self.plan = None
            wm.ge_edit = result.get("edit_id") or first.get("edit_id", "")
            self.revision = result.get("revision") or first.get("revision") or self.revision
            if len(targets) == 1:
                self.revisions[targets[0]] = self.revision
                if self.recovered_plan and operation == "game.editor.apply":
                    self.recovered.pop(targets[0], None)
                    self.recovered_plan = False
            if targets == self.client.config["targets"]:
                self.client.config["revision"] = self.revision

    def tick(self):
        events = sorted(self.folder.glob("*.event"))
        self.pending = len(events)
        if unsafe():
            return
        if self.job:
            self.finish(bpy.context.window_manager)
        for path in events[:25]:
            try:
                self.receive(json.loads(path.read_text(encoding="utf8")))
            finally:
                path.unlink(missing_ok=True)


def choose(wm, name):
    action = studio.actions[name]
    wm.ge_action = name
    wm.ge_params = compact(action.get("params", {}))
    target = action.get("target")
    if target == "world":
        targets = studio.client.config["targets"]
    elif target in {"editor_session", "session", "editor"}:
        targets = studio.client.config["editor_session_ids"]
    elif target == "scene" and studio.session:
        targets = [studio.session.target]
    else:
        targets = []
    wm.ge_targets = ",".join(targets)


class B3D_OT_editor(bpy.types.Operator):
    bl_idname = "b3d.editor"
    bl_label = "B3D · 遊戲工作區"
    action: bpy.props.StringProperty()

    def execute(self, ctx):
        wm = ctx.window_manager
        key = self.action
        try:
            if key == "launch":
                studio.launch(wm)
            elif key == "attach":
                studio.start("game.editor.attach", [studio.world(ctx)], {"panel": wm.ge_panel})
            elif key == "result":
                wm.clipboard = json.dumps(studio.reply, ensure_ascii=False, indent=2)
                self.report({"INFO"}, "結果已複製")
            elif key.startswith("game."):
                choose(wm, key)
            elif key in {"run", "copy"}:
                name = wm.ge_action
                params = json.loads(wm.ge_params)
                if not isinstance(params, dict) or name not in studio.actions:
                    raise ValueError("請選取動作並填寫 JSON 物件")
                args = [name, ids(wm.ge_targets), params, wm.ge_base or None]
                if key == "copy":
                    wm.clipboard = compact(studio.client.request(*args))
                    self.report({"INFO"}, "CLI 請求已複製")
                else:
                    studio.start(*args)
            elif key in {"checkpoint", "plan"}:
                changes = studio.changes(ctx)
                world = changes[0]["world_id"]
                studio.plan = None
                studio.recovered_plan = False
                studio.start("checkpoint" if key == "checkpoint" else "game.editor.plan",
                             [world], {"changes": changes}, studio.revisions.get(world, studio.revision))
            elif key == "revalidate":
                world = studio.world(ctx)
                studio.plan = None
                studio.recovered_plan = True
                studio.start("game.editor.plan", [world], {"changes": studio.recovered[world]},
                             studio.revisions[world])
            elif key == "apply":
                plan, targets, base, changes = studio.plan
                if not studio.recovered_plan and changes != studio.changes(ctx):
                    raise ValueError("選取或提案已變更，請重新比較")
                studio.start("game.editor.apply", targets, {"plan_id": plan}, base)
            elif key in {"undo", "redo"}:
                world = studio.world(ctx)
                studio.start("game.editor." + key, [world], {"edit_id": wm.ge_edit},
                             studio.revisions.get(world, studio.revision))
            elif key == "inspect":
                studio.start("game.editor.inspect", studio.client.config["editor_session_ids"], {})
            elif key in {"current", "proposed", "manual"}:
                scene, details = studio.conflict
                params = dict(choice=key, conflict_id=details["conflict_id"], reviewed_revision=details["revision"])
                if key == "manual":
                    params["changes"] = json.loads(wm.ge_manual)
                studio.start("game.edit.resolve", [scene], params, details["revision"])
            elif key == "commit_resolved":
                targets, row = studio.resolved
                studio.start("game.edit.sync", targets, dict(action="commit", proposal_id=row["proposal_id"]),
                             row["base_revision"])
            elif key == "paste":
                wm.ge_params = compact(json.loads(wm.clipboard))
            else:
                raise ValueError("未知操作")
            return {"FINISHED"}
        except Exception as exc:
            studio.status = "錯誤 · " + str(exc)
            self.report({"WARNING"}, studio.status)
            return {"CANCELLED"}


def button(layout, key, label, icon="NONE"):
    layout.operator("b3d.editor", text=label, icon=icon).action = key


class B3D_PT_editor(bpy.types.Panel):
    bl_label = "B3D · 遊戲工作區"
    bl_idname = "B3D_PT_editor"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "B3D"

    def draw(self, ctx):
        layout, wm = self.layout, ctx.window_manager
        config = studio.client.config
        layout.label(text=config["branch"] + " · " + str(studio.revision)[:16], icon="FILE_BLEND")
        layout.label(text=studio.status, icon="TIME" if studio.job else "INFO")
        if studio.pending:
            layout.label(text=f"等待安全點 · {studio.pending} 個事件")
        layout.prop(wm, "ge_panel")
        if studio.session:
            layout.prop(wm, "m8_world")
            if not config.get("editor_session_ids") or wm.m8_world not in config["targets"]:
                button(layout, "attach", "連接目前工作副本", "LINKED")
                return
        row = layout.row(align=True)
        button(row, "launch", "圖與時間軸", "WINDOW")
        button(row, "inspect", "檢查", "VIEWZOOM")
        box = layout.box()
        box.label(text=f"本機草稿 · 選取 {len(ctx.selected_objects)}", icon="OBJECT_DATA")
        if studio.recovered.get(ctx.scene.get("b3d_world")):
            button(box, "revalidate", "重新比較原檢查點的全部變更", "FILE_REFRESH")
        box.prop(wm, "ge_field")
        if wm.ge_field not in {"matrix", "position", "visible"}:
            box.prop(wm, "ge_value")
        else:
            box.label(text="讀取視口局部變換（公尺）" if wm.ge_field != "visible" else "讀取渲染可見性")
        if ctx.object:
            box.label(text=entity(ctx.object))
        row = box.row(align=True)
        row.enabled = not studio.job
        button(row, "checkpoint", "暫存", "FILE_TICK")
        button(row, "plan", "比較", "VIEWZOOM")
        if studio.plan:
            box.label(text="提案 · " + studio.plan[0][:20])
            for change in studio.plan[3][:6]:
                rid, field = change["resource_id"], change["field"]
                world = change["world_id"]
                source = studio.sources.get(world)
                if studio.session and world == wm.m8_world:
                    source = studio.session.fields
                node = source.get(rid, {}) if source is not None else {}
                old = node.get(field)
                if field == "position" and node.get("matrix"):
                    old = node["matrix"][3:12:4]
                box.label(text=world + " · " + rid + " · " + field)
                box.label(text="基準 " + compact(old) if source is not None else "此世界未載入視口，無本機基準")
                box.label(text="提案 " + compact(change["value"]))
            button(box, "apply", "提交已比較提案", "CHECKMARK")
        if wm.ge_edit:
            box.prop(wm, "ge_edit")
            row = box.row(align=True)
            button(row, "undo", "撤銷", "LOOP_BACK")
            button(row, "redo", "重做", "LOOP_FORWARDS")
        if studio.conflict:
            scene, details = studio.conflict
            box = layout.box()
            box.label(text="來源衝突 · " + scene, icon="ERROR")
            for change in details["conflicts"]:
                box.label(text=change["entity_id"] + " · " + change["field"])
                for name,key in (("基準","base"),("目前","current"),("提案","proposed")):
                    box.label(text=name + " " + compact(change[key]))
            box.prop(wm, "ge_manual")
            box.label(text="選擇解決方式並重新驗證")
            row = box.row(align=True)
            for key, name in (("current","目前"),("proposed","提案"),("manual","手動")):
                button(row, key, name)
        if studio.resolved:
            targets, resolved = studio.resolved
            box = layout.box()
            box.label(text="待提交解決提案 · " + targets[0])
            for change in resolved["changes"]:
                box.label(text=change["entity_id"] + " · " + change["field"] + " " + compact(change["value"]))
            button(box, "commit_resolved", "提交解決提案", "CHECKMARK")
        box = layout.box()
        box.prop(wm, "ge_search", icon="VIEWZOOM")
        query = wm.ge_search.lower().strip()
        matches = [a for name, a in studio.actions.items()
                   if (query in (name + a["description"]).lower() if query else wm.ge_panel in a["panels"])]
        start = wm.ge_page * 8
        if start or len(matches) > 8:
            box.prop(wm, "ge_page", text=f"頁 · {len(matches)} 個動作")
        visible = matches[start:start+8]
        for item in visible:
            button(box, item["operation"], item["operation"].removeprefix("game."),
                   "GREASEPENCIL" if item.get("writes") else "VIEWZOOM")
        if action := studio.actions.get(wm.ge_action):
            box = layout.box()
            box.label(text=wm.ge_action)
            box.label(text=action["description"])
            box.prop(wm, "ge_targets", text=action.get("target") or "目標")
            if action.get("required"):
                box.label(text="必填 · " + ", ".join(action["required"]))
            box.prop(wm, "ge_base")
            row = box.row(align=True)
            row.prop(wm, "ge_params")
            button(row, "paste", "", "PASTEDOWN")
            row = box.row(align=True)
            button(row, "copy", "複製請求", "COPYDOWN")
            button(row, "run", "執行寫入" if action.get("writes") else "查詢", "PLAY")
        studio.drawn_actions = (wm.ge_panel, wm.ge_search, wm.ge_page,
                                tuple(a["operation"] for a in visible), wm.ge_action if action else "")
        if studio.reply:
            box = layout.box()
            box.label(text=studio.last)
            lines = json.dumps(studio.reply, ensure_ascii=False, indent=2).splitlines()
            for line in lines[wm.ge_offset:wm.ge_offset+10]:
                box.label(text=line)
            box.prop(wm, "ge_offset", text=f"起始行 · {len(lines)} 行")
            button(box, "result", "複製完整結果", "COPYDOWN")


def tick():
    if not studio:
        return None
    previous = (studio.status, studio.pending)
    try:
        studio.tick()
    except Exception as exc:
        studio.status = "錯誤 · " + str(exc)
    if previous != (studio.status, studio.pending):
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    return 0.15


def reset_page(wm, ctx):
    wm.ge_page = 0


def focus_tools():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type != "VIEW_3D":
                continue
            for region in area.regions:
                if region.type == "UI" and hasattr(region, "active_panel_category"):
                    with bpy.context.temp_override(window=window, area=area, region=region):
                        try:
                            region.active_panel_category = "B3D"
                        except (AttributeError, TypeError, RuntimeError):
                            pass
            area.tag_redraw()


def register(session=None, config=None):
    global studio
    if session:
        config = {k: session.cfg[k] for k in ("workspace", "branch", "python")}
        config.update(targets=[], editor_session_ids=[], panel="level", surface="blender", revision="", actions=[])
    studio = Studio(config, session)
    bpy.app.driver_namespace["b3d_m18"] = studio
    bpy.context.preferences.view.show_splash = False
    wm = bpy.types.WindowManager
    wm.ge_panel = bpy.props.EnumProperty(name="工作區", items=PANEL_ITEMS, default=config["panel"], update=reset_page)
    wm.ge_field = bpy.props.EnumProperty(name="欄位", items=[
        ("position", "局部位置", "公尺"), ("matrix", "局部矩陣", "公尺"),
        ("visible", "可見性", "渲染"), ("base_color", "底色", "線性 RGBA"),
        ("parent", "父物件", "永久 ID 或 null")])
    wm.ge_value = bpy.props.StringProperty(name="值", default="[1,1,1,1]")
    wm.ge_edit = bpy.props.StringProperty(name="編輯 ID")
    wm.ge_manual = bpy.props.StringProperty(name="手動值")
    wm.ge_action = bpy.props.StringProperty(name="動作")
    wm.ge_search = bpy.props.StringProperty(name="搜尋全部動作", update=reset_page)
    wm.ge_page = bpy.props.IntProperty(name="頁", min=0)
    wm.ge_offset = bpy.props.IntProperty(name="行", min=0)
    wm.ge_params = bpy.props.StringProperty(name="JSON", default="{}")
    wm.ge_base = bpy.props.StringProperty(name="基準版本")
    wm.ge_targets = bpy.props.StringProperty(name="目標", description="逗號分隔多個永久 ID")
    bpy.utils.register_class(B3D_OT_editor)
    bpy.utils.register_class(B3D_PT_editor)
    bpy.app.timers.register(tick, first_interval=.15)
    if not session:
        for area in bpy.context.screen.areas:
            if area.type == "VIEW_3D":
                area.spaces.active.show_region_ui = True
        if not bpy.app.background:
            bpy.app.timers.register(focus_tools, first_interval=.4)
    if config.get("ready"):
        Path(config["ready"]).write_text("ok", encoding="utf8")


def unregister():
    global studio
    if bpy.app.timers.is_registered(focus_tools):
        bpy.app.timers.unregister(focus_tools)
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)
    for cls in (B3D_PT_editor, B3D_OT_editor):
        bpy.utils.unregister_class(cls)
    for prop in ("panel field value edit manual action search page offset params base targets").split():
        delattr(bpy.types.WindowManager, "ge_" + prop)
    bpy.app.driver_namespace.pop("b3d_m18", None)
    studio = None


if __name__ == "__main__":
    from game.editor import blender
    path = Path(sys.argv[sys.argv.index("--") + 1])
    blender.register(config=json.loads(path.read_text(encoding="utf8")))
