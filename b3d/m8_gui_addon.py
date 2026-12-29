"""B3D 的互動工作副本。所有 Blender 資料存取都在主執行緒。"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

import bpy
from mathutils import Matrix

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d.m8_gui import delta, equal, packet, pick, write


def entity(obj):
    return obj.get("b3d_id") or "object:" + obj.name


def material(mat):
    return (mat.get("b3d_id") or mat.get("b3d_gui_original") or "material:" + mat.name) if mat else None


def color_socket(mat):
    if mat.use_nodes:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                return node.inputs["Base Color"]
    return None


def read(obj, units):
    matrix = obj.matrix_local.copy()
    matrix.translation *= units
    values = dict(matrix=[v for row in matrix for v in row],
                  parent=entity(obj.parent) if obj.parent else None,
                  visible=not obj.hide_render,
                  materials=[material(slot.material) for slot in obj.material_slots if slot.material],
                  components=json.loads(obj.get("b3d_components", "{}")))
    if obj.material_slots and (mat := obj.material_slots[0].material):
        socket = color_socket(mat)
        values["base_color"] = list(socket.default_value if socket else mat.diffuse_color)
    if obj.type == "CAMERA":
        values["camera"] = dict(type=obj.data.type, lens=obj.data.lens, sensor_fit=obj.data.sensor_fit,
                                sensor_width=obj.data.sensor_width, sensor_height=obj.data.sensor_height,
                                ortho_scale=obj.data.ortho_scale * units,
                                clip_start=obj.data.clip_start * units, clip_end=obj.data.clip_end * units)
    if obj.type == "LIGHT":
        values["light"] = dict(type=obj.data.type, energy=obj.data.energy, color=list(obj.data.color))
        if hasattr(obj.data, "size"):
            values["light"]["size"] = obj.data.size * units
    return values


def install(objects, fields, units):
    """先驗證可逆映射，任何實際套用失敗均回復至工作副本前值。"""
    if fields.keys() != objects.keys():
        raise ValueError("物件集合已變更，請另存本機差異並重新連線。")
    mats = {material(m): m for m in bpy.data.materials if not m.get("b3d_gui_original")}
    current = {key: read(obj, units) for key, obj in objects.items()}
    edits = delta(current, {key: {k: v for k, v in data.items() if k in current[key]}
                            for key, data in fields.items()})
    for edit in edits:
        obj, field, value = objects[edit["entity_id"]], edit["field"], edit["value"]
        if field == "materials" and (len(value) != len(obj.material_slots) or any(
                k and k not in mats and k != f"instance:{entity(obj)}:{i}" for i,k in enumerate(value))):
            raise ValueError("材質已替換，請以新版本重連工作副本。")
        if field == "parent" and value and value not in objects:
            raise ValueError("找不到父物件。")
    undo = []

    def assign(target, prop, value):
        old = getattr(target, prop)
        if isinstance(old, Matrix) or prop in {"color", "diffuse_color", "default_value"}:
            old = old.copy() if hasattr(old, "copy") else tuple(old)
        undo.append(lambda: setattr(target, prop, old))
        setattr(target, prop, value)

    def swap(slot, mat):
        assign(slot, "link", "OBJECT")
        assign(slot, "material", mat)

    def component(obj, data):
        old = obj.get("b3d_components", "{}")
        undo.append(lambda: obj.__setitem__("b3d_components", old))
        obj["b3d_components"] = json.dumps(data, ensure_ascii=False)

    order = {"parent": 0, "matrix": 1, "materials": 2, "base_color": 3}
    try:
        for edit in sorted(edits, key=lambda e: order.get(e["field"], 4)):
            obj, field, value = objects[edit["entity_id"]], edit["field"], edit["value"]
            if field == "parent":
                assign(obj, "parent", objects.get(value))
            elif field == "matrix":
                matrix = Matrix([value[i:i + 4] for i in range(0, 16, 4)])
                matrix.translation /= units
                assign(obj, "matrix_local", matrix)
            elif field == "visible":
                assign(obj, "hide_render", not value)
                assign(obj, "hide_viewport", not value)
            elif field == "materials":
                for slot, key in zip(obj.material_slots, value):
                    mat = mats.get(key)
                    if key and not mat:
                        mat = slot.material.copy()
                        if "b3d_gui_original" in mat:
                            del mat["b3d_gui_original"]
                        mat["b3d_id"] = key
                    swap(slot, mat)
            elif field == "base_color":
                slot = obj.material_slots[0]
                mat = slot.material
                if mat.users > 1:
                    mat = mat.copy()
                    swap(slot, mat)
                socket = color_socket(mat)
                if socket:
                    assign(socket, "default_value", value)
                assign(mat, "diffuse_color", value)
            elif field in {"light", "camera"}:
                if obj.data.users > 1:
                    assign(obj, "data", obj.data.copy())
                for key, val in value.items():
                    if key in {"size", "ortho_scale", "clip_start", "clip_end"}:
                        val /= units
                    assign(obj.data, key, val)
            elif field == "components":
                component(obj, value)
        bpy.context.view_layer.update()
        for change in edits:
            key, field = change["entity_id"], change["field"]
            if field != "materials" and not equal(read(objects[key], units)[field], change["value"]):
                raise ValueError(f"無法還原 {key} 的 {field}")
    except Exception:
        for revert in reversed(undo):
            revert()
        raise


def unsafe():
    wm = bpy.context.window_manager
    return (bpy.context.mode != "OBJECT" or wm.is_interface_locked or
            any(op.bl_idname.startswith("TRANSFORM_OT_") for w in wm.windows
                for op in w.modal_operators))


class Session:
    def __init__(self, path):
        self.folder = path.parent
        self.cfg = json.loads(path.read_text(encoding="utf8"))
        self.target = self.cfg["scene_id"]
        self.revision = self.cfg["revision"]
        self.cursor = self.cfg["cursor"]
        self.fields = self.cfg["fields"]
        self.sequence = 1
        self.status, self.note = "ready", ""
        self.job = self.retry = self.proposal = None
        self.changes = []
        self.scene_name = self.cfg.get("scene")
        if not self.scene_name:
            matches = [s.name for s in bpy.data.scenes
                       if set(self.fields).issubset(entity(o) for o in s.objects)]
            if len(matches) != 1:
                raise ValueError("請明示唯一原生場景。")
            self.scene_name = matches[0]
        self.base = self.snapshot()
        if self.fields.keys() != self.base.keys():
            raise ValueError("永久 ID 與已連接場景不一致。")
        self.last = None
        self.last_scan = 0
        self.report("ready")

    @property
    def scene(self):
        if Path(bpy.data.filepath).resolve() != Path(self.cfg["working_copy"]).resolve():
            raise ValueError("檔案已切換，請重新連線。")
        return bpy.data.scenes[self.scene_name]

    def objects(self):
        objects = {}
        for obj in self.scene.objects:
            key = entity(obj)
            if key in objects:
                raise ValueError("重複的永久 ID，請另存副本重新配對。")
            if key in self.fields:
                objects[key] = obj
        return objects

    def snapshot(self):
        bpy.context.view_layer.update()
        units = self.scene.unit_settings.scale_length
        return {k: read(o, units) for k, o in self.objects().items()}

    def report(self, status, note=""):
        self.status, self.note = status, note
        data = dict(status=status, message=note, revision=self.revision, cursor=self.cursor,
                    changes=self.changes, connection_id=self.cfg["connection_id"],
                    proposal_id=self.proposal, instance_id=bpy.context.window_manager.m8_instance)
        if data != self.last:
            write(self.folder / "status.json", data)
            self.last = data
            for win in bpy.context.window_manager.windows:
                for area in win.screen.areas:
                    if area.type == "VIEW_3D":
                        area.tag_redraw()

    def submit(self, request, done):
        # 請求在啟動 CLI 前保存。Blender 不等待背景求值或編譯完成。
        filename = self.folder / (request["request_id"] + ".json")
        write(filename, request)
        reply = filename.with_suffix(".reply")
        with reply.open("wb") as out, (self.folder / "cli.log").open("ab") as err:
            proc = subprocess.Popen(
                [self.cfg["python"], "-m", "b3d", "execute", "--file", str(filename), "--json"],
                cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1"},
                stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.job = proc, reply, request, done
        self.report("running", request["operation"])

    def sync(self, action, done, **kw):
        params = dict(action=action, connection_id=self.cfg["connection_id"], **kw)
        base = None if action == "pull" else self.revision
        self.submit(packet(self.cfg, "game.edit.sync", self.target, params, base), done)

    def poll(self):
        if self.job and self.job[0].poll() is not None:
            _, reply, request, done = self.job
            self.job = None
            self.retry = request, done
            result = json.loads(reply.read_text(encoding="utf8"))
            if result.get("request_id") != request["request_id"]:
                raise ValueError("回覆與請求不符。")
            if not result["success"]:
                err = result["error"]
                raise ValueError(err["code"] + " " + err["message"])
            if request["operation"] == "game.render.inspect":
                self.retry = None
                self.report("ready")
                done(result["result"]["items"])
                return
            item, = result["result"]["items"]
            if item.get("error"):
                raise ValueError(str(item["error"]))
            self.retry = None
            self.report("ready")
            done(item)

    def tick(self):
        try:
            if (self.folder / "detach").exists():
                self.report("offline", "已中止連線，提案保留於工作副本。")
                return None
            if unsafe():
                self.report("busy", "等待編輯或變換結束。")
                return .25
            if self.status == "busy":
                self.report("running" if self.job else "ready")
            self.poll()
            if time.monotonic() >= self.last_scan + .5:
                self.last_scan = time.monotonic()
                self.changes = delta(self.base, self.snapshot())
                self.report(self.status, self.note)
        except Exception as exc:
            self.report("failed", str(exc))
        return .15

    def pull(self, item):
        if delta(self.base, self.snapshot()):
            raise ValueError("有未提交差異，已保留本機修改。")
        install(self.objects(), item["fields"], self.scene.unit_settings.scale_length)
        self.fields, self.cursor = item["fields"], item["cursor"]
        self.revision, self.base = item["revision"], self.snapshot()
        self.report("ready", "已更新工作副本。")

    def proposed(self, item):
        self.proposal = item["proposal_id"]
        self.sequence += 1
        self.report("ready", "提案已保存。")

    def committed(self, item):
        self.proposal = None
        self.revision, self.base = item["revision"], self.sent
        self.changes = delta(self.base, self.snapshot())
        if self.changes:
            self.report("ready", "已提交，仍有後續本機修改。")
        else:
            self.sync("pull", self.pull, cursor=self.cursor)

    def play(self, item):
        wm = bpy.context.window_manager
        wm.m8_manifest = item["manifest_digest"]
        self.submit(packet(self.cfg, "game.play.start", self.world,
                           dict(manifest_digest=wm.m8_manifest, scenario_id="island.relight",
                                mode="windowed", seed=42)), self.started)

    def started(self, item):
        bpy.context.window_manager.m8_instance = item["instance_id"]
        self.report("ready", "試玩已啟動。")

    def stopped(self, item):
        bpy.context.window_manager.m8_instance = ""
        self.report("ready", f"試玩結束於 tick {item.get('tick', '?')}。")

    def select(self, wm):
        obj = self.objects()[wm.m8_entity]
        win = next((w for w in wm.windows if w.scene == self.scene and obj.name in w.view_layer.objects), None)
        if not win:
            raise ValueError("請切換到工作副本的場景與視圖層。")
        layer = win.view_layer
        for target in layer.objects:
            target.select_set(target == obj, view_layer=layer)
        layer.objects.active = obj

    def locate(self, items):
        from b3d.game import data_root
        wm = bpy.context.window_manager
        instance, view, x, y = self.pick_params
        if view >= len(items) or "manifest" not in items[view]:
            raise ValueError("視角尚未發布，請確認任務與視角編號。")
        root = data_root(Path(self.cfg["workspace"]), self.cfg["branch"])
        key = pick(root, items[view]["manifest"], instance, self.target, self.revision, x, y)
        if key not in self.objects():
            raise ValueError("本機副本找不到該實體。")
        wm.m8_entity = key
        self.select(wm)
        self.report("ready", "已定位 " + key)

    def compile_private(self, item):
        source = dict(asset_id=self.private_id, revision=item["revision"])
        self.submit(packet(self.cfg, "game.asset.compile", self.world,
                           dict(sources=[source], private=True)), self.play)

    def action(self, action):
        if self.job or unsafe() or self.status == "offline":
            raise ValueError("等待上一筆作業完成或重新連線。")
        wm = bpy.context.window_manager
        if action == "retry":
            self.submit(*self.retry)
        elif action == "pull":
            self.sync("pull", self.pull, cursor=self.cursor)
        elif action == "propose":
            self.sent = self.snapshot()
            self.changes = delta(self.base, self.sent)
            if not self.changes or self.proposal:
                raise ValueError("沒有可新增的提案。")
            self.sync("propose", self.proposed, changes=self.changes, sequence=self.sequence,
                      actor="blender." + self.cfg["connection_id"])
        elif action == "commit":
            if not self.proposal:
                raise ValueError("請先建立提案。")
            self.sync("commit", self.committed, proposal_id=self.proposal)
        elif action == "private":
            self.world = wm.m8_world
            self.private_id = "private_" + uuid4().hex
            private = self.folder / (self.private_id + ".blend")
            if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(private), copy=True):
                raise ValueError("無法保存私有快照。")
            write(private.with_suffix(".parent.json"), dict(asset_id=self.target, revision=self.revision))
            params = dict(path=str(private), format="blend", scene=self.scene_name, parent_revision=self.revision)
            self.submit(packet(self.cfg, "game.asset.import", self.private_id, params), self.compile_private)
        elif action == "play":
            self.world = wm.m8_world
            self.play(dict(manifest_digest=wm.m8_manifest))
        elif action == "stop":
            self.submit(packet(self.cfg, "game.play.stop", wm.m8_instance, {}), self.stopped)
        elif action == "local_color":
            slot = self.objects()[wm.m8_entity].material_slots[0]
            old = material(slot.material)
            mat = slot.material.copy()
            if "b3d_id" in mat:
                del mat["b3d_id"]
            mat["b3d_gui_original"] = old
            slot.link = "OBJECT"
            slot.material = mat
        elif action == "select":
            self.select(wm)
        elif action == "pick":
            self.pick_params = wm.m8_instance, wm.m8_view, wm.m8_x, wm.m8_y
            self.submit(packet(self.cfg, "game.render.inspect", None, {"task_id": wm.m8_task}), self.locate)


class B3D_OT_m8(bpy.types.Operator):
    bl_idname = "b3d.m8"
    bl_label = "B3D 遊戲操作"
    action: bpy.props.StringProperty()

    def execute(self, context):
        try:
            session.action(self.action)
            return {"FINISHED"}
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}


class B3D_PT_m8(bpy.types.Panel):
    bl_label = "B3D · 遊戲工作副本"
    bl_idname = "B3D_PT_m8"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "B3D"

    def draw(self, context):
        wm, layout = context.window_manager, self.layout
        layout.label(text=session.target + " · " + session.revision[:16])
        layout.label(text=session.status + " " + session.note)
        layout.enabled = not session.job and session.status not in {"busy", "offline"}
        if session.retry:
            layout.operator("b3d.m8", text="重送上一筆").action = "retry"
        box = layout.box()
        box.label(text=f"目標及元件 · {len(session.fields)}")
        box.prop(wm, "m8_entity")
        box.operator("b3d.m8", text="定位永久 ID").action = "select"
        if session.fields.get(wm.m8_entity, {}).get("materials"):
            box.operator("b3d.m8", text="複製首槽材質再改色").action = "local_color"
        if context.object and entity(context.object) in session.fields:
            key = entity(context.object)
            box.label(text=key)
            for name, value in session.fields[key].get("components", {}).items():
                box.label(text=f"{name} · {value}")
        box = layout.box()
        box.label(text=f"資產依賴 · {len(session.cfg['dependencies'])}")
        for dep in session.cfg["dependencies"]:
            box.label(text=str(dep.get("path", dep) if isinstance(dep, dict) else dep))
        box = layout.box()
        box.label(text=f"本機差異 · {len(session.changes)}")
        for change in session.changes:
            key, field = change["entity_id"], change["field"]
            box.label(text=key + " · " + field)
            box.label(text=str(session.base.get(key, {}).get(field)) + " → " + str(change["value"]))
        row = box.row(align=True)
        for op, title in (("pull", "拉取"), ("propose", "送提案"), ("commit", "提交")):
            row.operator("b3d.m8", text=title).action = op
        if session.proposal:
            box.label(text=session.proposal)
        box = layout.box()
        for prop in ("m8_world", "m8_manifest", "m8_instance"):
            box.prop(wm, prop)
        row = box.row(align=True)
        row.operator("b3d.m8", text="Play").action = "play"
        row.operator("b3d.m8", text="Stop").action = "stop"
        box.operator("b3d.m8", text="用私有快照試玩").action = "private"
        box = layout.box()
        box.prop(wm, "m8_task")
        row = box.row(align=True)
        for prop in ("m8_view", "m8_x", "m8_y"):
            row.prop(wm, prop)
        box.operator("b3d.m8", text="定位畫面命中物件").action = "pick"


path = Path(sys.argv[sys.argv.index("--") + 1])
try:
    bpy.context.preferences.view.show_splash = False
    wm_type = bpy.types.WindowManager
    wm_type.m8_world = bpy.props.StringProperty(name="世界", default="island")
    wm_type.m8_manifest = bpy.props.StringProperty(name="清單摘要")
    wm_type.m8_instance = bpy.props.StringProperty(name="試玩實例")
    wm_type.m8_task = bpy.props.StringProperty(name="畫面任務")
    wm_type.m8_view = bpy.props.IntProperty(name="視角", min=0)
    wm_type.m8_x = bpy.props.IntProperty(name="X", min=0)
    wm_type.m8_y = bpy.props.IntProperty(name="Y", min=0)
    session = Session(path)
    choices = [(k, field.get("name", k), k) for k, field in session.fields.items()]
    wm_type.m8_entity = bpy.props.EnumProperty(name="物件", items=choices)
    bpy.utils.register_class(B3D_OT_m8)
    bpy.utils.register_class(B3D_PT_m8)
    bpy.app.driver_namespace["b3d_m8_session"] = session
    try:
        from game.editor.blender import register
        register(session)
    except ImportError:
        pass
    except Exception:
        import traceback
        traceback.print_exc()
    bpy.app.timers.register(session.tick, first_interval=.25)
except Exception as exc:
    write(path.parent / "status.json", dict(status="failed", message=str(exc)))
    raise
