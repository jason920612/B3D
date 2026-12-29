"""Blender RNA 與操作器探索。讀寫與呼叫分別限制在已實作的明確清單。"""

import math

from b3d import B3DError
from . import creative_road


_CALLS = frozenset({"object.shade_smooth", "object.shade_flat"})
_WINDOW_OPERATORS = {
    "screen.screenshot": "使用 Blender 視窗擷取畫面，或改用 view.capture 取得場景預覽。",
    "view3d.view_camera": "在 Blender 的 3D 視窗切換攝影機，或改用 render.image 取得攝影機畫面。",
}
_VECTORS = frozenset({"location", "rotation_euler", "scale", "dimensions"})
_WRITE = _VECTORS
_READ = _WRITE | {"type", "name", "bounds", "hide_render"}

# 僅收錄 tests/test_creative_api.py 的獨立 Blender 行程已實測的識別。
# 新包裝、新模式或新建置在通過相同驗收前不會自動取得此狀態。
_EVIDENCE = {
    ("4b433dc91dcc", "headless"): frozenset({
        "object.shade_smooth", "object.shade_flat", "Object.name", "Object.type",
        "Object.hide_render", "Object.location", "Object.rotation_euler",
        "Object.scale", "Object.dimensions",
    }),
}


def _invalid(message):
    raise B3DError("INVALID_ARGUMENT", message)


def _object(bpy, name):
    if not isinstance(name, str) or not name:
        _invalid("請提供物件 name 或永久 ID。")
    matches = [o for o in bpy.context.scene.objects
               if o.name == name or o.get("b3d_id") == name]
    if not matches:
        raise B3DError("NOT_FOUND", "找不到指定物件。", {"name": name})
    if len(matches) != 1:
        _invalid("名稱或 ID 有歧義，請指定唯一物件。")
    return matches[0]


def _read(obj, field):
    if field == "bounds":
        from mathutils import Vector
        if obj.type not in {"MESH", "CURVE", "FONT", "SURFACE", "META"}:
            return None
        points = [obj.matrix_world @ Vector(v) for v in obj.bound_box]
        return {"min": [min(c) for c in zip(*points)], "max": [max(c) for c in zip(*points)]}
    if not isinstance(field, str) or field not in _READ:
        _invalid("此屬性無法透過 api.get 讀取。")
    value = getattr(obj, field)
    return list(value) if field in _VECTORS else value


def _set(obj, field, value):
    if not isinstance(field, str) or field not in _WRITE:
        raise B3DError("PERMISSION_DENIED", "此屬性未開放寫入。")
    if (not isinstance(value, list) or len(value) != 3
            or not all(type(n) in (int, float) and -1e30 <= n <= 1e30 and math.isfinite(n)
                       for n in value)):
        _invalid("向量必須是三個有限數值。")
    if field == "dimensions" and any(x < 0 for x in value):
        _invalid("尺寸不得為負數。")
    if obj.is_property_readonly(field):
        raise B3DError("PERMISSION_DENIED", "此物件的指定欄位唯讀。")
    setattr(obj, field, value)


def _operator_id(identifier):
    return identifier.removeprefix("bpy.ops.")


def _call(bpy, obj, operator):
    if isinstance(operator, str) and bpy.app.background:
        name = _operator_id(operator)
        if name in _WINDOW_OPERATORS:
            raise B3DError("CAPABILITY_UNAVAILABLE", "此操作需要 Blender 圖形視窗。",
                           {"operator": name, "mode": "headless", "requires": "gui",
                            "alternative": _WINDOW_OPERATORS[name]})
    if not isinstance(operator, str) or _operator_id(operator) not in _CALLS:
        raise B3DError("PERMISSION_DENIED", "原生操作尚未開放，請先查詢 api.coverage。")
    identifier = _operator_id(operator)
    context = bpy.context
    if obj.type != "MESH" or context.mode != "OBJECT" or not obj.is_editable:
        raise B3DError("CAPABILITY_UNAVAILABLE", "需要物件模式中的可編輯網格。")
    if obj.data.users > 1 or not obj.data.is_editable:
        raise B3DError("CAPABILITY_UNAVAILABLE", "請先分離共享或唯讀網格。")
    # 只改指定物件，保留其他操作者既有的選取集。
    op = getattr(bpy.ops.object, identifier.split(".")[1])
    with context.temp_override(active_object=obj, object=obj, selected_objects=[obj],
                               selected_editable_objects=[obj]):
        if not op.poll():
            raise B3DError("CAPABILITY_UNAVAILABLE", "Blender 操作前置條件不符。")
        if "FINISHED" not in op("EXEC_DEFAULT"):
            raise B3DError("EXECUTION_FAILED", "原生操作未完成。")
    return {"operator": identifier, "status": "FINISHED"}


def _catalog(bpy):
    for namespace in dir(bpy.ops):
        if not namespace.startswith("_"):
            for member in dir(getattr(bpy.ops, namespace)):
                if not member.startswith("_"):
                    yield "operator", namespace + "." + member
    for name in dir(bpy.types):
        if not name.startswith("_") and hasattr(getattr(bpy.types, name), "bl_rna"):
            yield "rna", name
    for prop in bpy.types.Object.bl_rna.properties:
        yield "property", "Object." + prop.identifier


def _environment(bpy):
    return {"version": bpy.app.version_string, "build": bpy.app.build_hash.decode("ascii", "replace"),
            "mode": "headless" if bpy.app.background else "gui", "context": bpy.context.mode,
            "road_capabilities": [key for key in (creative_road.OPERATOR, creative_road.NODE)
                                  if creative_road.available(bpy, key)]}


def _entry(kind, identifier, env):
    paths = []
    if identifier in env.get("road_capabilities", ()):
        paths = ["geometry.road" if identifier == creative_road.NODE else "mesh.road"]
    if kind == "operator" and identifier in _CALLS:
        paths = ["api.call"]
    if kind == "property":
        field = identifier.split(".")[1]
        if field in _READ:
            paths.append("api.get")
        if field in _WRITE:
            paths.append("api.set")
    # 不把可列舉或已包裝視作此建置的實機驗收。
    verified = identifier in _EVIDENCE.get((env["build"], env["mode"]), ())
    prefix = "bpy.ops." if kind == "operator" else "bpy.types."
    if kind == "operator" and identifier in _WINDOW_OPERATORS:
        return {"kind": kind, "identifier": identifier, "native": prefix + identifier,
                "paths": [], "verified": False, "supported": False, "evidence": None,
                "requires": "gui", "reason": _WINDOW_OPERATORS[identifier]}
    return {"kind": kind, "identifier": identifier, "native": prefix + identifier,
            "paths": paths, "verified": verified, "supported": bool(paths),
            "evidence": "tests/test_creative_api.py" if verified else None,
            "requires": ("OBJECT, writable collection" if identifier in env.get("road_capabilities", ())
                         else "OBJECT, editable single-user mesh" if kind == "operator" else "object")
            if paths else None, "reason": None if verified else
            ("此建置及模式尚未驗收。" if paths else "未開放，僅供探索。")}


def _describe(bpy, params):
    identifier = params.get("identifier")
    if not isinstance(identifier, str):
        _invalid("請提供 identifier。")
    identifier = _operator_id(identifier).removeprefix("bpy.types.")
    for kind, key in _catalog(bpy):
        if key != identifier:
            continue
        env = _environment(bpy)
        result = dict(_entry(kind, key, env), environment=env)
        if kind == "operator":
            group, op = key.split(".")
            rna = getattr(getattr(bpy.ops, group), op).get_rna_type()
        elif kind == "rna":
            rna = getattr(bpy.types, key).bl_rna
        else:
            prop = bpy.types.Object.bl_rna.properties[key.split(".")[1]]
            return dict(result, description=prop.description, type=prop.type,
                        readonly=prop.is_readonly, unit=prop.unit)
        return dict(result, description=rna.description,
                    properties=[{"identifier": p.identifier, "type": p.type,
                                 "readonly": p.is_readonly} for p in rna.properties
                                if p.identifier != "rna_type"])
    raise B3DError("NOT_FOUND", "找不到指定的 Blender 識別。")


def _coverage(bpy, params):
    kind, query = params.get("kind"), params.get("query", "")
    if kind not in (None, "operator", "rna", "property") or not isinstance(query, str):
        _invalid("kind 可指定 operator、rna 或 property，query 為字串。")
    start, size = params.get("offset", 0), params.get("limit", 20)
    if type(start) is not int or start < 0 or type(size) is not int or not 1 <= size <= 500:
        _invalid("offset 不得為負數，limit 須介於 1 和 500。")
    env = _environment(bpy)
    term = query.lower()
    entries = sorted((k, i) for k, i in _catalog(bpy)
                     if (not kind or k == kind) and term in i.lower())
    return {"environment": env, "total": len(entries), "offset": start,
            "items": [_entry(k, i, env) for k, i in entries[start:start + size]],
            "next_offset": start + size if start + size < len(entries) else None}


def execute(step, directory):
    import bpy
    op = step["operation"]
    params = step.get("parameters", {})
    if op == "api.coverage":
        return _coverage(bpy, params)
    if op == "api.describe":
        return _describe(bpy, params)
    obj = _object(bpy, params.get("name"))
    obj_info = {"id": obj.get("b3d_id"), "name": obj.name}
    if op == "api.call":
        return dict(obj_info, **_call(bpy, obj, params.get("operator")))
    if op not in {"api.get", "api.set"}:
        _invalid("未知原生操作。")
    field = params.get("field")
    bpy.context.view_layer.update()
    if op == "api.set":
        _set(obj, field, params.get("value"))
        bpy.context.view_layer.update()
    if field is None:
        return dict(obj_info, **{k: _read(obj, k) for k in sorted(_READ - {"name"})})
    return dict(obj_info, field=field, value=_read(obj, field))
