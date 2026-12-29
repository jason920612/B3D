"""背景 Blender 的材質、拍攝及動畫操作。"""

import math
import re
import uuid

from b3d import B3DError


def _require(valid, field, reason):
    if not valid:
        raise B3DError("INVALID_ARGUMENT", f"{field} {reason}", {"field": field})


def _number(value, field, low=-1e20, high=1e20, *, integer=False):
    types = (int,) if integer else (int, float)
    _require(type(value) in types and low <= value <= high and math.isfinite(value),
             field, f"須為 {low} 至 {high} 的" + ("整數" if integer else "有限數值"))
    return value


def _vec(value, field, low=-1e20, high=1e20):
    _require(isinstance(value, list) and len(value) == 3, field, "須含三個分量")
    return [_number(x, field, low, high) for x in value]


def _color(value):
    if not isinstance(value, str):
        return _vec(value, "color", 0, 1)
    _require(re.fullmatch("#[0-9a-fA-F]{6}", value), "color", "須為 #RRGGBB 色碼")
    rgb = [int(value[i:i+2], 16) / 255 for i in (1, 3, 5)]
    return [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in rgb]


def _name(value):
    _require(isinstance(value, str) and value.strip() and "\x00" not in value,
             "name", "須為非空名稱或 ID")
    return value


def _lookup(items, name):
    _name(name)
    matches = [o for o in items if o.name == name or o.get("b3d_id") == name]
    if not matches:
        raise B3DError("NOT_FOUND", f"找不到 {name}", {"name": name})
    _require(len(matches) == 1, "name", f"{name} 有重複名稱或 ID")
    return matches[0]


def _unused(items, name):
    _require(len(name.encode("utf-8")) <= 63, "name", "最多 63 個 UTF-8 位元組")
    _require(not any(o.name == name or o.get("b3d_id") == name for o in items),
             "name", f"{name} 已存在")


def _assign(obj, mat):
    _require(hasattr(obj.data, "materials"), "name", "指定物件不支援材質")
    # 共用幾何的其他實例保留原有表面與材質槽。
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    return {"id": obj.get("b3d_id"), "name": obj.name, "material": mat.name}


def _material(scene, p, name):
    import bpy
    _unused(bpy.data.materials, name)
    mat = bpy.data.materials.new(name)
    mat["b3d_id"] = "mat_" + uuid.uuid4().hex
    # 單獨建立的材質在下一次 scene.run 仍可使用。
    mat.use_fake_user = True
    mat.use_nodes = True
    shader = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    color = [*_color(p.get("color", "#dddddd")), 1]
    mat.diffuse_color = color
    shader.inputs["Base Color"].default_value = color
    for key, socket, lo, hi in (
        ("metallic", "Metallic", 0, 1), ("roughness", "Roughness", 0, 1),
        ("transmission", "Transmission Weight", 0, 1), ("ior", "IOR", 1, 1000),
        ("coat", "Coat Weight", 0, 1), ("emission_strength", "Emission Strength", 0, 1e12),
    ):
        if key in p:
            shader.inputs[socket].default_value = _number(p[key], key, lo, hi)
    if "emission" in p:
        shader.inputs["Emission Color"].default_value = [*_color(p["emission"]), 1]
        if "emission_strength" not in p:
            shader.inputs["Emission Strength"].default_value = 1
    if "object" in p:
        _assign(_lookup(scene.objects, p["object"]), mat)
    return {"name": name, "id": mat["b3d_id"], "color": color[:3], "object": p.get("object")}


def _background(scene, p):
    import bpy
    color = _color(p.get("color"))
    strength = _number(p.get("strength", 1), "strength", 0)
    world = bpy.data.worlds.new("B3D Environment")
    world.use_nodes = True
    background = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")
    background.inputs["Color"].default_value = [*color, 1]
    background.inputs["Strength"].default_value = strength
    scene.world = world
    return {"color": color, "strength": strength}


def _create(scene, name, p, camera):
    import bpy
    from mathutils import Vector
    _unused(bpy.data.objects, name)
    position = Vector(_vec(p.get("location"), "location"))
    direction = None
    if "target" in p or camera:
        direction = Vector(_vec(p.get("target"), "target")) - position
        _require(direction.length > 1e-8, "target", "不可與 location 重疊")
    if camera:
        data = bpy.data.cameras.new(name)
        _require(p.get("type", "PERSP") in ("PERSP", "ORTHO"), "type", "僅支援 PERSP、ORTHO")
        data.type = p.get("type", "PERSP")
        data.lens = _number(p.get("lens", 50), "lens", 1)
        data.ortho_scale = _number(p.get("ortho_scale", 6), "ortho_scale", 1e-5)
        data.clip_start = _number(p.get("clip_start", .01), "clip_start", 1e-6)
        data.clip_end = _number(p.get("clip_end", 1000), "clip_end", 1e-6)
        _require(data.clip_end > data.clip_start, "clip_end", "必須大於 clip_start")
        if "aperture" in p or "focus_distance" in p:
            data.dof.use_dof = True
            data.dof.aperture_fstop = _number(p.get("aperture", 5.6), "aperture", .1)
            data.dof.focus_distance = _number(p.get("focus_distance", direction.length),
                                              "focus_distance", 1e-6)
    else:
        kind = p.get("type", "AREA")
        _require(kind in ("POINT", "AREA", "SPOT", "SUN"), "type", "不是可用的燈光類別")
        data = bpy.data.lights.new(name, kind)
        data.energy = _number(p.get("energy", 2 if kind == "SUN" else 500), "energy", 0)
        data.color = _color(p.get("color", "#ffffff"))
        if kind == "AREA":
            data.size = _number(p.get("size", 3), "size", 1e-6)
        elif kind in ("POINT", "SPOT"):
            data.shadow_soft_size = _number(p.get("size", .1), "size", 0)
        if kind == "SUN":
            data.angle = _number(p.get("angle", .00918), "angle", 0, math.pi)
        if kind == "SPOT":
            data.spot_size = _number(p.get("angle", math.pi / 4), "angle", math.pi / 180, math.pi)
    obj = bpy.data.objects.new(name, data)
    obj["b3d_id"] = "obj_" + uuid.uuid4().hex
    scene.collection.objects.link(obj)
    obj.location = position
    if direction is not None:
        obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    if camera:
        scene.camera = obj
    return {"name": obj.name, "id": obj["b3d_id"], "location": list(position), "type": data.type}


def _frame(value, key="frame"):
    return _number(value, key, -1048574, 1048574, integer=True)


def _timeline(scene, p):
    start = _frame(p.get("start"), "start")
    end = _frame(p.get("end"), "end")
    _require(0 <= start <= end, "end", "範圍須滿足 0 ≤ start ≤ end")
    scene.frame_start = start
    scene.frame_end = end
    if "fps" in p:
        scene.render.fps = _number(p["fps"], "fps", 1, 32767, integer=True)
        scene.render.fps_base = 1.0
    scene.frame_set(_frame(p.get("frame", start)))
    return {"start": start, "end": end, "frame": scene.frame_current,
            "fps": scene.render.fps / scene.render.fps_base}


_CHANNELS = {"location": "location", "rotation": "rotation_euler", "scale": "scale"}


def _keys(p):
    frames = p.get("frames")
    _require(isinstance(frames, list) and frames, "frames", "不可為空")
    result = {}
    for key in frames:
        _require(isinstance(key, dict) and len(key) >= 2 and set(key) <= _CHANNELS.keys() | {"frame"},
                 "frames", "每筆應含 frame 與位置、旋轉、縮放中至少一項")
        frame = _frame(key.get("frame"))
        _require(frame not in result, "frames", f"影格 {frame} 重複")
        result[frame] = {_CHANNELS[channel]: _vec(values, channel)
                         for channel, values in key.items() if channel != "frame"}
    return result


def _curves(obj):
    data = obj.animation_data
    if not data or not data.action:
        return []
    # 只操作此物件的 Action slot。Blender 4.5 以上支援 layered action。
    return [bag.fcurves for layer in data.action.layers
            for strip in layer.strips if strip.type == "KEYFRAME"
            for bag in strip.channelbags if bag.slot_handle == data.action_slot_handle]


def _track(scene, obj, p):
    keys = _keys(p)
    mode = p.get("interpolation", "LINEAR")
    _require(mode in ("LINEAR", "BEZIER", "CONSTANT"), "interpolation",
             "請選擇 LINEAR、BEZIER 或 CONSTANT")
    replace = p.get("replace_location", False)
    _require(isinstance(replace, bool), "replace_location", "必須是布林值")
    _require(not replace or any("location" in channels for channels in keys.values()),
             "replace_location", "須有新的位置關鍵幀")
    data = obj.animation_data
    if data and data.action and data.action.users > 1:
        old_slot = data.action_slot_handle
        data.action = data.action.copy()
        data.action_slot_handle = old_slot
    if replace:
        for curves in _curves(obj):
            for curve in list(curves):
                if curve.data_path == "location":
                    curves.remove(curve)
    for frame, channels in sorted(keys.items()):
        for path, value in channels.items():
            if path == "rotation_euler":
                obj.rotation_mode = "XYZ"
            setattr(obj, path, value)
            if not obj.keyframe_insert(data_path=path, frame=frame):
                raise B3DError("EXECUTION_FAILED", "無法插入關鍵幀", {"path": path, "frame": frame})
    for curves in _curves(obj):
        for curve in curves:
            for point in curve.keyframe_points:
                if curve.data_path in keys.get(point.co.x, {}):
                    point.interpolation = mode
            curve.update()
    scene.frame_set(scene.frame_current)
    return {"name": obj.name, "id": obj.get("b3d_id"), "frames": len(keys),
            "start": min(keys), "end": max(keys), "interpolation": mode}


def execute(step, directory):
    import bpy
    operation = step["operation"]
    p = step["parameters"]
    scene = bpy.context.scene
    if operation == "world.background":
        return _background(scene, p)
    if operation == "animation.timeline":
        return _timeline(scene, p)
    name = _name(p.get("name"))
    if operation == "material.create":
        return _material(scene, p, name)
    if operation == "material.assign":
        return _assign(_lookup(scene.objects, name), _lookup(bpy.data.materials, p.get("material")))
    if operation in ("camera.create", "light.create"):
        return _create(scene, name, p, operation == "camera.create")
    if operation == "animation.track":
        return _track(scene, _lookup(scene.objects, name), p)
    raise B3DError("CAPABILITY_UNAVAILABLE", f"不支援 {operation}")
