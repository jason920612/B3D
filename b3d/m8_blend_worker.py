"""Blender 專用背景交換程序。所有欄位採白名單，來源檔不執行腳本或原地儲存。"""
import base64
import hashlib
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Matrix

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError
from b3d.migration_probe import roads


def entity_id(obj):
    return obj.get("b3d_id") or "object:" + obj.name


def material_id(mat):
    return mat.get("b3d_id") or "material:" + mat.name


def _shader(mat):
    if mat.use_nodes:
        return next((n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)


def base_color(mat):
    node = _shader(mat)
    return list(node.inputs["Base Color"].default_value if node else mat.diffuse_color)


def _matrix(values, unit):
    result = Matrix([values[i:i+4] for i in range(0, 16, 4)])
    if not result.determinant() or list(result[3]) != [0, 0, 0, 1]:
        raise B3DError("INVALID_ARGUMENT", "不支援奇異或投影變換。")
    result.translation /= unit
    return result


def _read_matrix(matrix, unit):
    value = matrix.copy()
    if not value.determinant():
        raise B3DError("INVALID_ARGUMENT", "物件變換不可逆。")
    value.translation *= unit
    return [x for row in value for x in row]


def _geometry(mesh, unit):
    mesh.calc_loop_triangles()
    uv = mesh.uv_layers.active
    points, normals, coords, indices, slots, seen = [], [], [], [], [], {}
    for tri in mesh.loop_triangles:
        slots.append(tri.material_index)
        for loop in tri.loops:
            i = mesh.loops[loop].vertex_index
            normal = tuple(mesh.corner_normals[loop].vector)
            coord = tuple(uv.data[loop].uv) if uv else ()
            key = (i, normal, coord)
            if key not in seen:
                seen[key] = len(points)
                points.append([c * unit for c in mesh.vertices[i].co])
                normals.append(normal)
                if uv:
                    coords.append(coord)
            indices.append(seen[key])
    return dict(positions=points, normals=normals, uv=coords, indices=indices, slots=slots)


def _image(image, result, root):
    if image.packed_file:
        data = bytes(image.packed_file.data)
    else:
        path = Path(bpy.path.abspath(image.filepath, library=image.library)).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise B3DError("MISSING_DEPENDENCY", "找不到授權根目錄內的材質貼圖。",
                           {"chain": [bpy.data.filepath, image.name, str(path)]})
        data = path.read_bytes()
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8"):
        mime = "image/jpeg"
    else:
        raise B3DError("CAPABILITY_UNAVAILABLE", "貼圖需為 PNG 或 JPEG。", {"image": image.name})
    key = image.get("b3d_id") or "texture:" + hashlib.sha256(data).hexdigest()
    result["textures"][key] = dict(mime=mime, data=base64.b64encode(data).decode("ascii"))
    return key


def _material(mat, result, root):
    key = material_id(mat)
    if key in result["materials"]:
        return key
    node = _shader(mat)
    if mat.use_nodes and not node:
        raise B3DError("CAPABILITY_UNAVAILABLE", "無法映射此材質節點圖。", {"material": mat.name})
    row = dict(base_color=base_color(mat), metallic=mat.metallic, roughness=mat.roughness, texture=None)
    if node:
        for label, field in (("Metallic", "metallic"), ("Roughness", "roughness"),
                             ("Emission Strength", "emission_strength")):
            row[field] = node.inputs[label].default_value
        row["emissive"] = list(node.inputs["Emission Color"].default_value[:3])
        for label, field in (("Base Color", "texture"), ("Normal", "normal_texture"),
                             ("Emission Color", "emissive_texture"), ("Metallic", "metallic_texture"),
                             ("Roughness", "roughness_texture")):
            socket = node.inputs[label]
            if socket.is_linked:
                tex = socket.links[0].from_node
                if tex.type == "NORMAL_MAP" and tex.inputs["Color"].is_linked:
                    tex = tex.inputs["Color"].links[0].from_node
                if tex.type != "TEX_IMAGE" or not tex.image:
                    raise B3DError("CAPABILITY_UNAVAILABLE", "僅支援直接影像貼圖。",
                                   {"material": mat.name, "field": label})
                row[field] = _image(tex.image, result, root)
                row[field + "_color_space"] = tex.image.colorspace_settings.name
    result["materials"][key] = row
    return key


def _index(objects, get_key):
    result = {}
    for obj in objects:
        key = get_key(obj)
        if not isinstance(key, str) or key in result:
            raise B3DError("REVISION_CONFLICT", "識別碼重複或無效，需指定配對。",
                           {"name": obj.name, "id": key})
        result[key] = obj
    return result


def _properties(obj, unit):
    d = obj.data
    if obj.type == "CAMERA":
        return dict(camera=dict(type=d.type, lens=d.lens, sensor_fit=d.sensor_fit, sensor_width=d.sensor_width, sensor_height=d.sensor_height, ortho_scale=d.ortho_scale * unit,
                                clip_start=d.clip_start * unit, clip_end=d.clip_end * unit))
    if obj.type == "LIGHT":
        light = dict(type=d.type, color=list(d.color), energy=d.energy)
        if hasattr(d, "size"):
            light["size"] = d.size * unit
        return dict(light=light)
    return {}


def _snapshot(scene, params, dependencies):
    view = scene.view_layers.get(params["view_layer"]) if params.get("view_layer") else scene.view_layers[0]
    if not view:
        raise B3DError("NOT_FOUND", "找不到指定的檢視層。")
    collection = scene.collection
    if params.get("collection"):
        collection = next((x for x in [scene.collection, *scene.collection.children_recursive]
                           if x.name == params["collection"]), None)
        if not collection:
            raise B3DError("NOT_FOUND", "找不到指定的集合。")
    if "frame" in params and params["frame"] is not None:
        scene.frame_set(params["frame"])
    unit = scene.unit_settings.scale_length
    root = Path(params.get("dependency_root") or Path(bpy.data.filepath).parent).resolve()
    metadata = dict(scene=scene.name, scene_id=scene.get("b3d_id"), collection=collection.name,
                    frame=scene.frame_current, fps=scene.render.fps / scene.render.fps_base,
                    view_layer=view.name, unit=scene.unit_settings.system, meters_per_unit=unit,
                    view_transform=scene.view_settings.view_transform, look=scene.view_settings.look,
                    exposure=scene.view_settings.exposure, gamma=scene.view_settings.gamma,
                    version=bpy.app.version_string, build_hash=bpy.app.build_hash.decode("ascii", "replace"),
                    resolution=[scene.render.resolution_x, scene.render.resolution_y],
                    camera=entity_id(scene.camera) if scene.camera else None)
    result = dict(nodes={}, meshes={}, materials={}, textures={}, metadata=metadata,
                  losses=[], dependencies=dependencies)
    _index(bpy.data.materials, material_id)
    objects = _index(collection.all_objects, entity_id)
    with bpy.context.temp_override(scene=scene, view_layer=view):
        view.update()
        graph = bpy.context.evaluated_depsgraph_get()
        static_roads = {obj.name for obj, *_ in roads()}

        def capture(obj, ev, key, parent, matrix, instance=False):
            source = {k: obj.get(k) for k in ("b3d_id", "b3d_world_tool", "b3d_source",
                                             "b3d_bake_provenance", "facade", "street_id")}
            generated = bool(source["b3d_world_tool"] or source["b3d_source"] or
                             source["facade"] or source["street_id"] or instance)
            source.update(name=obj.name, generated=generated, kind="generated" if generated else "native")
            source["modifiers"] = [dict(type=m.type, name=m.name) for m in obj.modifiers]
            source["geometry_nodes"] = sorted({n.bl_idname for m in obj.modifiers
                                               if m.type == "NODES" and m.node_group
                                               for n in m.node_group.nodes})
            if "GeometryNodeB3DRoad" in source["geometry_nodes"]:
                source["can_bake"] = obj.name in static_roads
            node = dict(name=obj.name, parent=parent, matrix=_read_matrix(matrix, unit),
                        visible=not ev.hide_render, mesh=None, materials=[], source=source,
                        components=json.loads(obj.get("b3d_components", "{}")), **_properties(ev, unit))
            if ev.type in ("MESH", "CURVE", "SURFACE", "FONT"):
                mesh = ev.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
                try:
                    geom = _geometry(mesh, unit)
                    if geom["indices"]:
                        mesh_id = obj.data.get("b3d_id") or "mesh:" + obj.data.name
                        if mesh_id in result["meshes"] and result["meshes"][mesh_id] != geom:
                            mesh_id += ":" + key
                        node["mesh"] = mesh_id
                        result["meshes"][mesh_id] = geom
                        for slot in ev.material_slots if any(s.material for s in ev.material_slots) else []:
                            if not slot.material:
                                raise B3DError("MISSING_DEPENDENCY", "材質槽為空。", {"chain": [key, slot.name]})
                            node["materials"].append(_material(slot.material, result, root))
                finally:
                    ev.to_mesh_clear()
            elif ev.type not in ("LIGHT", "CAMERA", "EMPTY"):
                raise B3DError("CAPABILITY_UNAVAILABLE", "不支援的物件型別。",
                               {"type": ev.type, "entity_id": key})
            if key in result["nodes"]:
                raise B3DError("REVISION_CONFLICT", "實例識別碼重複。", {"entity_id": key})
            result["nodes"][key] = node

        for key, obj in sorted(objects.items()):
            ev = obj.evaluated_get(graph)
            parent = entity_id(obj.parent) if obj.parent else None
            if parent not in objects:
                parent = None
            matrix = ev.parent.matrix_world.inverted() @ ev.matrix_world if parent else ev.matrix_world
            capture(obj, ev, key, parent, matrix)
        for item in graph.object_instances:
            if not item.is_instance or not item.parent:
                continue
            parent = entity_id(item.parent.original)
            if parent in objects:
                suffix = ".".join(str(x) for x in item.persistent_id if x != 2147483647)
                ev = item.object
                key = f"{parent}/instance/{entity_id(ev.original)}/{suffix}"
                capture(ev.original, ev, key, parent,
                        item.parent.matrix_world.inverted() @ item.matrix_world, True)
    return result

def _set_properties(obj, field, values, unit):
    if field == "camera" and values.get("type") in ("perspective", "orthographic"):
        kind = values["type"]
        spec = values[kind]
        values = dict(sensor_fit="VERTICAL", clip_start=spec["znear"])
        if "zfar" in spec:
            values["clip_end"] = spec["zfar"]
        if kind == "perspective":
            values.update(type="PERSP", sensor_height=36, lens=18 / math.tan(spec["yfov"] / 2))
        else:
            values.update(type="ORTHO", ortho_scale=2 * spec["ymag"])
    fields = {"camera": {"type", "lens", "ortho_scale", "clip_start", "clip_end",
                         "sensor_fit", "sensor_width", "sensor_height"},
              "light": {"type", "color", "energy", "size"}}
    if obj.type != field.upper() or set(values) - fields[field]:
        raise B3DError("INVALID_ARGUMENT", "相機或燈光欄位無效。", {"field": field})
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    if "type" in values:
        obj.data.type = values["type"]
    for k, value in values.items():
        if k in ("ortho_scale", "clip_start", "clip_end", "size"):
            value /= unit
        setattr(obj.data, k, value)


def _assign(obj, ids, materials):
    if not ids and not obj.material_slots:
        return
    if len(ids) != len(obj.material_slots):
        if obj.data.users > 1:
            obj.data = obj.data.copy()
            obj.data["b3d_id"] = "mesh:" + entity_id(obj)
        if any(f.material_index >= len(ids) for f in obj.data.polygons) and ids:
            raise B3DError("INVALID_ARGUMENT", "材質槽數量不足。")
        obj.data.materials.clear()
        for key in ids:
            obj.data.materials.append(materials[key])
    for i, key in enumerate(ids):
        obj.material_slots[i].link = "OBJECT"
        obj.material_slots[i].material = materials[key]


def _edit(scene, changes):
    objects = _index(scene.objects, entity_id)
    materials = _index(bpy.data.materials, material_id)
    unit = scene.unit_settings.scale_length
    for change in changes:
        key, field, value = (change[k] for k in ("entity_id", "field", "value"))
        if key not in objects:
            raise B3DError("NOT_FOUND", "找不到可直接編輯的原生物件。", {"entity_id": key})
        obj = objects[key]
        if obj.library or len(obj.users_scene) > 1:
            raise B3DError("REVISION_CONFLICT", "跨場景或連結物件需先建立獨立副本。", {"entity_id": key})
        obj["b3d_id"] = key
        if field == "matrix":
            obj.matrix_local = _matrix(value, unit)
        elif field == "position":
            matrix = obj.matrix_local.copy()
            matrix.translation = [x / unit for x in value]
            obj.matrix_local = matrix
        elif field == "visible" and type(value) is bool:
            obj.hide_render = not value
        elif field == "parent":
            parent = objects[value] if value is not None else None
            if parent and (obj == parent or parent in obj.children_recursive):
                raise B3DError("INVALID_ARGUMENT", "父子關係形成循環。")
            local = obj.matrix_local.copy()
            obj.parent = parent
            obj.matrix_parent_inverse.identity()
            obj.matrix_local = local
        elif field == "components" and isinstance(value, dict):
            obj["b3d_components"] = json.dumps(value, sort_keys=True, allow_nan=False)
        elif field == "materials":
            _assign(obj, value, materials)
        elif field == "base_color":
            index = change.get("slot", 0)
            if not obj.material_slots and index == 0 and obj.type == "MESH":
                if obj.data.users > 1:
                    obj.data = obj.data.copy()
                    obj.data["b3d_id"] = "mesh:" + key
                obj.data.materials.append(bpy.data.materials.new("Base"))
            slot = obj.material_slots[index]
            mat = slot.material
            new_id = f"instance:{key}:{index}"
            if material_id(mat) != new_id or mat.users > 1:
                mat = mat.copy()
                mat["b3d_id"] = new_id
                slot.link = "OBJECT"
                slot.material = mat
            mat.diffuse_color = value
            node = _shader(mat)
            if node:
                if node.inputs["Base Color"].is_linked:
                    raise B3DError("CAPABILITY_UNAVAILABLE", "基色由節點控制，請更換材質。")
                node.inputs["Base Color"].default_value = value
        elif field in ("camera", "light"):
            _set_properties(obj, field, value, unit)
        elif field in ("delete", "deleted") and value is True:
            if obj.children:
                raise B3DError("REVISION_CONFLICT", "需先重綁子物件。")
            bpy.data.objects.remove(obj, do_unlink=True)
            del objects[key]
        else:
            raise B3DError("INVALID_ARGUMENT", "不支援直接修改此欄位。", {"field": field})
        scene.view_layers[0].update()


def _new_material(key, row, textures, directory):
    mat = bpy.data.materials.new(key)
    mat["b3d_id"] = key
    mat.use_nodes = True
    shader = _shader(mat)
    shader.inputs["Base Color"].default_value = mat.diffuse_color = row["base_color"]
    shader.inputs["Roughness"].default_value = row.get("roughness", .5)
    shader.inputs["Metallic"].default_value = row.get("metallic", 0)
    if row.get("emissive"):
        shader.inputs["Emission Color"].default_value = [*row["emissive"][:3], 1]
        shader.inputs["Emission Strength"].default_value = row.get("emission_strength", 1)
    tree = mat.node_tree
    for label, field in (("Base Color", "texture"), ("Normal", "normal_texture"),
                         ("Emission Color", "emissive_texture"), ("Metallic", "metallic_texture"),
                         ("Roughness", "roughness_texture")):
        img_id = row.get(field)
        if not img_id:
            continue
        data = base64.b64decode(textures[img_id]["data"], validate=True)
        suffix = ".png" if textures[img_id]["mime"] == "image/png" else ".jpg"
        file = directory / (hashlib.sha256(data).hexdigest() + suffix)
        file.write_bytes(data)
        image = bpy.data.images.load(str(file))
        image["b3d_id"] = img_id
        image.pack()
        image.filepath = "//" + file.name
        color = field in ("texture", "emissive_texture")
        image.colorspace_settings.name = row.get(field + "_color_space", "sRGB" if color else "Non-Color")
        tex = tree.nodes.new("ShaderNodeTexImage")
        tex.image = image
        output = tex.outputs["Color"]
        if field == "normal_texture":
            normal = tree.nodes.new("ShaderNodeNormalMap")
            tree.links.new(output, normal.inputs["Color"])
            output = normal.outputs["Normal"]
        tree.links.new(output, shader.inputs[label])
    return mat


def _new_mesh(key, geom):
    mesh = bpy.data.meshes.new(key)
    mesh["b3d_id"] = key
    indices = geom["indices"]
    if len(indices) % 3 or any(type(i) is not int or not 0 <= i < len(geom["positions"]) for i in indices):
        raise B3DError("INVALID_ARGUMENT", "三角形索引無效。", {"mesh": key})
    mesh.from_pydata(geom["positions"], [], [indices[i:i+3] for i in range(0, len(indices), 3)])
    if mesh.validate():
        raise B3DError("INVALID_ARGUMENT", "網格需修復。", {"mesh": key})
    if geom.get("uv"):
        uv = mesh.uv_layers.new(name="UV0")
        for i, index in enumerate(indices):
            uv.data[i].uv = geom["uv"][index]
    if geom.get("normals"):
        mesh.polygons.foreach_set("use_smooth", [True] * len(mesh.polygons))
        mesh.normals_split_custom_set_from_vertices(geom["normals"])
    mesh.update()
    return mesh


def _create(asset, params, directory):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = params.get("scene") or asset.get("metadata", {}).get("scene") or "Scene"
    scene.unit_settings.system = "METRIC"
    if asset.get("metadata", {}).get("resolution"):
        scene.render.resolution_x, scene.render.resolution_y = asset["metadata"]["resolution"]
    materials = {k: _new_material(k, v, asset["textures"], directory)
                 for k, v in asset["materials"].items()}
    meshes = {k: _new_mesh(k, v) for k, v in asset["meshes"].items()}
    objects = {}
    for key, node in asset["nodes"].items():
        name = node.get("name") or key
        data = meshes[node["mesh"]] if node.get("mesh") else None
        if node.get("camera"):
            data = bpy.data.cameras.new(name)
        if node.get("light"):
            data = bpy.data.lights.new(name, node["light"]["type"])
        obj = bpy.data.objects.new(name, data)
        scene.collection.objects.link(obj)
        objects[key] = obj
        obj["b3d_id"] = key
        obj.hide_render = not node.get("visible", True)
        obj["b3d_components"] = json.dumps(node.get("components", {}), sort_keys=True)
        for k in ("b3d_world_tool", "b3d_source", "b3d_bake_provenance", "facade", "street_id"):
            if node.get("source", {}).get(k) is not None:
                obj[k] = node["source"][k]
        for field in ("camera", "light"):
            if field in node:
                _set_properties(obj, field, node[field], 1)
        if node.get("mesh"):
            _assign(obj, node.get("materials", []), materials)
            slots = asset["meshes"][node["mesh"]].get("slots")
            if slots:
                obj.data.polygons.foreach_set("material_index", slots)
    for key, node in asset["nodes"].items():
        obj = objects[key]
        if node.get("parent"):
            parent = objects[node["parent"]]
            if parent == obj or parent in obj.children_recursive:
                raise B3DError("INVALID_ARGUMENT", "父子關係形成循環。")
            obj.parent = parent
        obj.matrix_basis = _matrix(node["matrix"], 1)
    scene.camera = objects.get(asset.get("metadata", {}).get("camera"))
    return scene


def _open(path, params):
    if "FINISHED" not in bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False):
        raise B3DError("EXECUTION_FAILED", "無法開啟來源。")
    missing = [node.name for tree in bpy.data.node_groups for node in tree.nodes
               if node.type == "UNDEFINED" or node.bl_idname == "NodeUndefined"]
    if missing:
        raise B3DError("INCOMPATIBLE_ENGINE", "目前建置無法求值來源節點，請指定原生建置。",
                       {"missing_nodes": missing})
    selector = params.get("scene")
    scenes = [s for s in bpy.data.scenes if not selector or selector in (s.name, s.get("b3d_id"))]
    if len(scenes) != 1:
        raise B3DError("INVALID_ARGUMENT", "需指定唯一場景。", {"scenes": [s.name for s in bpy.data.scenes]})
    root = Path(params.get("dependency_root") or path.parent).resolve()
    deps = []
    for dep in sorted(set(bpy.utils.blend_paths(absolute=True, packed=False)) - {""}):
        resolved = Path(dep).resolve()
        if not resolved.is_relative_to(root) or not resolved.is_file():
            raise B3DError("MISSING_DEPENDENCY", "外部依賴不存在或超出授權根目錄。",
                           {"chain": [str(path), str(resolved)]})
        with resolved.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        deps.append(dict(path=resolved.relative_to(root).as_posix(), sha256=digest))
    return scenes[0], deps


def _pair(scene, params):
    """新名稱無法反推舊識別碼，須由呼叫者指明配對或確認新增。"""
    old = (params.get("previous") or {}).get("nodes", {})
    manual = params.get("pairing") or {}
    if not old and not manual:
        return False
    pending, changes, known = [], {}, set()
    for obj in scene.objects:
        key = "object:" + obj.name
        known.add(key)
        current = entity_id(obj)
        if key in manual:
            selected = manual[key]
            if selected is None:
                selected = key
            elif old and selected not in old:
                pending.append(dict(source=key, unknown_id=selected))
                continue
            if not isinstance(selected, str) or not selected or obj.library:
                pending.append(dict(source=key, invalid_id=selected))
            elif not obj.get("b3d_id") or current != selected:
                changes[obj] = selected
        elif not obj.get("b3d_id") and old and current not in old:
            possible = [uid for uid, value in old.items() if value.get("name") == obj.name]
            if len(possible) == 1:
                changes[obj] = possible[0]
            else:
                pending.append(dict(source=key, candidates=possible))
    pending.extend(dict(unknown_source=key) for key in manual if key not in known)
    if pending:
        raise B3DError("REVISION_CONFLICT", "無法唯一配對，請提供 pairing。", {"pending": pending})
    for obj, key in changes.items():
        obj["b3d_id"] = key
    _index(scene.objects, entity_id)
    return bool(changes)


def _execute(job):
    params = job["params"]
    paired = False
    if job.get("source"):
        scene, deps = _open(Path(job["source"]), params)
        if "changes" not in job:
            paired = _pair(scene, params)
        if job.get("changes"):
            _edit(scene, job["changes"])
    else:
        scene = _create(job["asset"], params, Path.cwd())
        deps = []
    if job.get("output") and (paired or deps or not job.get("if_deps")):
        destination = Path(job["output"])
        if destination.exists():
            raise B3DError("REVISION_CONFLICT", "候選檔已存在。")
        if deps:
            if "FINISHED" not in bpy.ops.file.pack_all():
                raise B3DError("MISSING_DEPENDENCY", "Blender 無法打包所有依賴。")
        if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(destination), compress=True, copy=True):
            raise B3DError("EXECUTION_FAILED", "無法另存候選檔。")
    return _snapshot(scene, params, deps)


if __name__ == "__main__":
    request, output = map(Path, sys.argv[sys.argv.index("--") + 1:])
    try:
        payload = _execute(json.loads(request.read_text("utf-8")))
        text = json.dumps(payload, allow_nan=False, separators=(",", ":"))
    except Exception as exc:
        err = exc if isinstance(exc, B3DError) else B3DError("INVALID_ARGUMENT", str(exc))
        text = json.dumps({"error": dict(code=err.code, message=err.message, details=err.details)})
    with output.open("x", encoding="utf-8") as f:
        f.write(text)

