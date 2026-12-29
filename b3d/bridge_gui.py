"""Blender 4.5 內執行的本機協作橋接。所有 bpy 讀寫都在主執行緒。"""

import json
import math
import os
from pathlib import Path
import sys
import time
import traceback

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from b3d import B3DError


PALETTE = {"blue": "#2780c4", "brick": "#e59165"}


def _hex(mat):
    def srgb(v):
        v = min(1, max(0, v))
        return round(255 * (12.92 * v if v <= .0031308 else 1.055 * v**(1 / 2.4) - .055))

    return "#" + bytes(srgb(v) for v in mat.diffuse_color[:3]).hex()


def _facade(slot):
    mat = slot.material
    if not mat or mat.use_nodes:
        raise ValueError("外牆需要可讀取的純色材質。")
    code = _hex(mat)
    name = mat.get("b3d_facade", mat.name)
    return name if PALETTE.get(name) == code else code


def _material(value):
    # 原材質可能由多個物件共用，換槽而不改共享資料。
    code = PALETTE.get(value, value).lower()
    mat = bpy.data.materials.get(value)
    if mat and not mat.use_nodes and _hex(mat) == code:
        return mat
    for other in bpy.data.materials:
        if other.get("b3d_facade") == value and not other.use_nodes and _hex(other) == code:
            return other
    mat = bpy.data.materials.new(value)
    mat["b3d_facade"] = value
    rgb = tuple(c / 3294.6 if c <= 10 else ((c / 255 + .055) / 1.055)**2.4
                for c in bytes.fromhex(code[1:]))
    mat.diffuse_color = (*rgb, 1)
    mat.roughness = .68
    return mat


def _equal(a, b):
    if isinstance(a, str) and isinstance(b, str):
        return a.lower() == b.lower()
    return math.isclose(a, b, rel_tol=2e-6)


def _items(fields):
    for target, props in fields.items():
        for field, value in props.items():
            yield (target, field), value


class Bridge:
    def __init__(self, config, folder):
        self.config = config
        self.folder = folder
        self.scene_id = config["scene_id"]
        self.root = Path(config["root"])
        self.revision = config["revision"]
        self.pending = {}
        self.submitted = {}
        self.last_status = None
        self.last_write = 0
        self.targets = set(config["fields"]) - {"camera"}
        scene, houses = self.objects()
        self.locked = {k: obj["b3d_asset_id"] for k, obj in houses.items()
                       if "b3d_asset_id" in obj}
        self.lens = scene.camera.data.ortho_scale
        self.scales = {k: obj.scale.z for k, obj in houses.items()}
        self.applied = self.read()
        self.apply(config["fields"])

    def objects(self):
        # Undo 可替換 RNA 實例，因此每次從穩定 ID 重新定位。
        scene = bpy.data.scenes.get(self.scene_id)
        if not scene or not scene.camera or scene.camera.data.type != "ORTHO":
            raise ValueError("場景或正投影攝影機已變更。")
        houses = {}
        for obj in scene.objects:
            key = obj.get("b3d_id")
            if key not in self.targets:
                continue
            if key in houses or not obj.material_slots:
                raise ValueError(f"建築 ID 重複或失去材質槽 {key}")
            houses[key] = obj
        if self.targets != houses.keys():
            raise ValueError("有建築遺失，已暫停同步。")
        return scene, houses

    def read(self):
        scene, houses = self.objects()
        fields = {"camera": {"ortho_scale": scene.camera.data.ortho_scale / self.lens}}
        for target, obj in houses.items():
            fields[target] = {"scale": obj.scale.z / self.scales[target]}
            if target not in self.locked:
                fields[target]["facade"] = _facade(obj.material_slots[0])
        return fields

    def apply(self, remote):
        scene, houses = self.objects()
        local = self.read()
        for (target, field), value in _items(remote):
            if (target, field) in self.pending or (field == "facade" and target in self.locked):
                continue
            if field == "facade":
                obj = houses[target]
                if not _equal(local[target][field], value):
                    slot = obj.material_slots[0]
                    if obj.data.users > 1:
                        slot.link = "OBJECT"
                    slot.material = _material(value)
                if obj.get("facade") != value:
                    obj["facade"] = value
            elif not _equal(local[target][field], value):
                if target == "camera":
                    scene.camera.data.ortho_scale = self.lens * value
                else:
                    houses[target].scale.z = self.scales[target] * value
        actual = self.read()
        for key, value in _items(remote):
            if key[1] == "facade" and key[0] in self.locked:
                continue
            if key not in self.pending and not _equal(actual[key[0]][key[1]], value):
                raise ValueError(f"Blender 無法套用 {key}")
        self.applied = actual
        self.submitted.clear()

    def report(self, status, **extra):
        content = dict(status=status, revision=self.revision, fields=self.applied,
                       session_id=self.config.get("session_id"),
                       conflicts=[v[0] for v in self.pending.values()], **extra)
        if self.locked:
            content["locked_facades"] = self.locked
            content["warning"] = "綁定共用資產的外牆不參與協作材質覆寫。"
        if content == self.last_status and time.monotonic() - self.last_write < 3:
            return
        try:
            _report(self.folder, content)
        except PermissionError:
            if self.last_status:
                return
            raise
        self.last_status = content
        self.last_write = time.monotonic()

    def tick(self):
        try:
            if bpy.context.mode != "OBJECT" or bpy.context.window_manager.is_interface_locked:
                self.report("busy")
                return .25
            if any(op.bl_idname.startswith("TRANSFORM_OT_")
                   for window in bpy.context.window_manager.windows for op in window.modal_operators):
                self.report("busy")
                return .25
            self.sync()
        except Exception as exc:
            if not self.last_status or self.last_status.get("error") != str(exc):
                traceback.print_exc()
            self.report("failed", error=str(exc))
            return 1.0
        return .25

    def sync(self):
        from b3d import collab_store

        remote = collab_store.status(self.root, self.scene_id)
        if remote["world_revision"] != self.config["world_revision"]:
            self.report("stale")
            return
        local = self.read()
        open_ids = {c["conflict_id"] for c in remote["conflicts"]}
        dirty = False
        for (target, field), value in _items(local):
            key = target, field
            if key in self.pending:
                conflict_id, candidate = self.pending[key]
                if conflict_id in open_ids:
                    continue
                del self.pending[key]
                if _equal(value, candidate):
                    continue
            elif _equal(value, self.submitted.get(key, self.applied[target][field])):
                continue
            # 同一檢查週期的所有本地改動都依據最後實際顯示的版本。
            try:
                collab_store.edit(self.root, self.scene_id, self.config["actor"],
                                  self.revision, target, field, value)
                # 若下一筆寫入失敗，重試只處理尚未送出的異動。
                self.submitted[key] = value
            except B3DError as exc:
                if exc.code != "REVISION_CONFLICT" or not exc.details.get("conflict_id"):
                    raise
                self.pending[key] = (exc.details["conflict_id"], value)
            dirty = True
        if dirty:
            remote = collab_store.status(self.root, self.scene_id)
            if remote["world_revision"] != self.config["world_revision"]:
                self.report("stale")
                return
        self.apply(remote["fields"])
        self.revision = remote["revision"]
        self.report("conflict" if self.pending else "ready")


def _report(folder, data):
    temp = folder / f"status.{os.getpid()}.tmp"
    temp.write_text(json.dumps(dict(data, updated_at=time.time()), ensure_ascii=False,
                               allow_nan=False), encoding="utf-8")
    temp.replace(folder / "status.json")


def main():
    path = Path(sys.argv[sys.argv.index("--") + 1])
    config = json.loads(path.read_text(encoding="utf-8-sig"))
    try:
        bridge = Bridge(config, path.parent)
        if config["mode"] == "export":
            destination = Path(config["blend"])
            if destination.exists() or destination.resolve() == Path(bpy.data.filepath).resolve():
                raise FileExistsError(destination)
            preview = Path(config["preview"])
            if preview.exists() or preview.resolve() == destination.resolve():
                raise FileExistsError(preview)
            bpy.context.view_layer.update()
            bpy.ops.wm.save_as_mainfile(filepath=str(destination), compress=True, copy=True)
            scene = bpy.context.scene
            angle = config.get("angle", "perspective")
            if angle in ("top", "front"):
                from b3d.blender_scene import frame_camera
                frame_camera(scene, angle)
                scene.camera.data.ortho_scale *= config["fields"]["camera"]["ortho_scale"]
                bpy.context.view_layer.update()
            scene.render.engine = "CYCLES"
            scene.cycles.device = "CPU"
            scene.render.image_settings.file_format = "PNG"
            scene.render.filepath = str(preview)
            bpy.ops.render.render(write_still=True)
        elif config["mode"] == "gui":
            # Each GUI session has an isolated preference directory. Skip Blender's
            # first-run modal in this process without saving preferences to disk.
            bpy.context.preferences.view.show_splash = False
            bpy.app.timers.register(bridge.tick, first_interval=.25)
        else:
            raise ValueError("未知橋接模式")
        bridge.report("ready")
    except Exception as exc:
        _report(path.parent, dict(status="failed", error=str(exc)))
        raise


if __name__ == "__main__":
    main()
