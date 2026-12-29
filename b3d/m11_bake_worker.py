"""Blender 專用工作程序。只在隔離目錄儲存來源副本，貼圖留在記憶體。"""
from array import array
import hashlib
import json
from pathlib import Path
import sys

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError
from b3d.m8_blend_worker import _open, entity_id, material_id
from b3d.m11_bake_graph import SOCKETS, inspect_input, texture, verify_uv


def open_checked(path, params):
    try:
        return _open(path, params)
    except B3DError as exc:
        # Blender 4.5 出廠材質會把本機筆刷來源記成弱引用。M8 已完成開檔、
        # 節點與唯一場景檢查，只在該弱引用是拒絕原因時重新列舉實際依賴。
        local = Path(bpy.utils.resource_path("LOCAL"))
        brush = (local / "datafiles/assets/brushes/essentials_brushes-gp_draw.blend").resolve()
        chain = exc.details.get("chain", [])
        if (exc.code != "MISSING_DEPENDENCY" or not chain or Path(chain[-1]) != brush or
                bpy.data.libraries or not brush.is_file()):
            raise
        paths = [Path(p).resolve() for p in bpy.utils.blend_paths(absolute=True, packed=False) if p]
        weak = [m for m in bpy.data.materials if m.library_weak_reference and
                Path(m.library_weak_reference.filepath).resolve() == brush]
        if not weak or paths.count(brush) != len(weak):
            raise
        scene = next(s for s in bpy.data.scenes if params["scene"] in (s.name, s.get("b3d_id")))
        root = Path(params.get("dependency_root", path.parent)).resolve()
        deps = []
        for dep in sorted(set(paths) - {brush}):
            if not dep.is_relative_to(root) or not dep.is_file():
                raise B3DError("MISSING_DEPENDENCY", "外部依賴不存在或超出授權根目錄。",
                               {"chain": [str(path), str(dep)]})
            with dep.open("rb") as stream:
                deps.append(dict(path=dep.relative_to(root).as_posix(),
                                 sha256=hashlib.file_digest(stream, "sha256").hexdigest()))
        return scene, deps


def open_copy(job):
    source = Path(job["source"])
    selector = job["selector"]
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != job["source_digest"]:
            raise B3DError("REVISION_CONFLICT", "開啟前來源版本已更動。")
    scene, deps = open_checked(source, {"scene": selector["scene"], "dependency_root": job["dependency_root"]})
    if bpy.data.libraries or any(data.animation_data and data.animation_data.drivers
                                 for data in (scene, *bpy.data.objects, *bpy.data.materials, *bpy.data.node_groups,
                                              *(m.node_tree for m in bpy.data.materials if m.node_tree))):
        raise B3DError("MATERIAL_UNSUPPORTED", "不烘焙連結程式庫或帶驅動程式的場景。")
    if deps and "revision" in selector:
        raise B3DError("MISSING_DEPENDENCY", "此 M8 版本尚有未固定的外部檔案。")
    if deps and "FINISHED" not in bpy.ops.file.pack_all():
        raise B3DError("MISSING_DEPENDENCY", "無法將相依檔案收進烘焙副本。")
    copy = Path.cwd() / "copy.blend"
    if copy.exists() or "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=str(copy), copy=True):
        raise B3DError("EXECUTION_FAILED", "建立隔離副本失敗。")
    scene, remaining = open_checked(copy, {"scene": selector["scene"]})
    if remaining:
        raise B3DError("MISSING_DEPENDENCY", "隔離副本尚有外部依賴。")
    return scene, deps


def select_surface(scene, src):
    matches = [obj for obj in scene.objects if entity_id(obj) == src["entity_id"]]
    if len(matches) != 1 or matches[0].type != "MESH":
        raise B3DError("INVALID_ARGUMENT", "請指定單一可識別的網格物件。")
    obj = matches[0]
    scene.frame_set(src["frame"])
    if scene.frame_current != src["frame"]:
        raise B3DError("INVALID_ARGUMENT", "影格超出目前引擎範圍。")
    layer = next((layer for layer in scene.view_layers if obj.name in layer.objects), None)
    if not layer:
        raise B3DError("INVALID_ARGUMENT", "物件未出現在可求值的視圖層。")
    with bpy.context.temp_override(scene=scene, view_layer=layer):
        layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        evaluated = obj.evaluated_get(dg)
        slot = src["slot"]
        if slot >= len(evaluated.material_slots) or not evaluated.material_slots[slot].material:
            raise B3DError("INVALID_ARGUMENT", "指定的材質槽不存在。")
        original = evaluated.material_slots[slot].material.original
        if not original.use_nodes:
            raise B3DError("MATERIAL_UNSUPPORTED", "需要使用材質節點的表面。")
        mesh = bpy.data.meshes.new_from_object(evaluated, preserve_all_data_layers=True, depsgraph=dg)
        matrix = evaluated.matrix_world.copy()
    if not matrix.determinant() or ("normal" in src["channels"] and matrix.determinant() < 0):
        raise B3DError("MATERIAL_UNSUPPORTED", "切線法線不接受鏡射物件，物件變換必須可逆。")
    if any(face.material_index != slot for face in mesh.polygons):
        raise B3DError("MATERIAL_UNSUPPORTED", "請選擇只有指定材質槽參與繪製的網格。")
    uv = mesh.uv_layers.active
    if not uv or uv.name != src["uv"] or not uv.active_render:
        raise B3DError("MATERIAL_INVALID", "指定 UV 必須同時是資料與渲染使用的 UV0。")
    mesh.calc_loop_triangles()
    verify_uv([tuple(tuple(uv.data[i].uv) for i in tri.loops) for tri in mesh.loop_triangles])
    return original, mesh, matrix


def inspect_graph(material, src):
    output = material.node_tree.get_output_node("CYCLES")
    if not output or len(output.inputs["Surface"].links) != 1:
        raise B3DError("MATERIAL_INVALID", "缺少唯一的 Cycles 材質表面。")
    shader = output.inputs["Surface"].links[0].from_node
    if shader.type != "BSDF_PRINCIPLED" or shader.mute or output.inputs["Displacement"].is_linked:
        raise B3DError("MATERIAL_UNSUPPORTED", "只支援可分離的 Principled BSDF，不支援位移。",
                       {"node": shader.name, "bake_channels": []})
    links, restrictions = {}, {}
    for key in SOCKETS:
        pin = shader.inputs[SOCKETS[key]]
        try:
            upstream = inspect_input(pin, src["uv"], key)
            if key == "emission":
                upstream += inspect_input(shader.inputs["Emission Strength"], src["uv"], key)
            if key in src["channels"]:
                links[key] = upstream
        except B3DError as exc:
            restrictions[key] = exc
    for key in src["channels"]:
        if key in restrictions:
            exc = restrictions[key]
            exc.details["bake_channels"] = sorted(SOCKETS.keys() - restrictions.keys())
            exc.details["frame"] = src["frame"]
            raise exc
    omitted = [s.name for s in shader.inputs if s.is_linked and
               s.name not in {SOCKETS[k] for k in src["channels"]} and
               not (s.name == "Emission Strength" and "emission" in src["channels"])]
    return output.name, shader.name, links, omitted


def isolate(src, mesh, matrix):
    # 新場景只含求值後的金屬或介電表面。原燈光、合成與檢視曝光不進入通道。
    scene = bpy.data.scenes.new("B3D_Bake")
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.frame_set(src["frame"])
    mesh.materials.clear()
    obj = bpy.data.objects.new("B3D_Bake", mesh)
    obj.matrix_world = matrix
    scene.collection.objects.link(obj)
    bpy.context.window.scene = scene
    layer = scene.view_layers[0]
    layer.objects.active = obj
    obj.select_set(True, view_layer=layer)
    layer.update()
    return scene, layer, obj


def transfer(tree, pin, target):
    if pin.is_linked:
        tree.links.new(pin.links[0].from_socket, target)
    elif pin.type == "VALUE" and target.type == "RGBA":
        target.default_value = [pin.default_value]*3 + [1.]
    else:
        target.default_value = pin.default_value


def bake_channel(original, out_name, shader_name, channel, src, size, obj):
    mat = original.copy()
    obj.data.materials.clear()
    obj.data.materials.append(mat)
    tree = mat.node_tree
    shader, output = tree.nodes[shader_name], tree.nodes[out_name]
    normal = channel == "normal"
    pin = shader.inputs[SOCKETS[channel]]
    if not normal:
        emit = tree.nodes.new("ShaderNodeEmission")
        transfer(tree, pin, emit.inputs["Color"])
        if channel == "emission":
            transfer(tree, shader.inputs["Emission Strength"], emit.inputs["Strength"])
        else:
            emit.inputs["Strength"].default_value = 1.
        tree.links.new(emit.outputs[0], output.inputs["Surface"])
    else:
        # 法線只使用受檢查的 Normal 輸入，不讓未選通道改變 BSDF。
        clean = tree.nodes.new("ShaderNodeBsdfPrincipled")
        if pin.is_linked:
            transfer(tree, pin, clean.inputs["Normal"])
        tree.links.new(clean.outputs[0], output.inputs["Surface"])
    image = bpy.data.images.new("M11_" + channel, width=size[0], height=size[1], alpha=True,
                                float_buffer=True, is_data=True)
    dest = tree.nodes.new("ShaderNodeTexImage")
    dest.image = image
    for node in tree.nodes:
        node.select = node == dest
    tree.nodes.active = dest
    bpy.context.view_layer.update()
    status = bpy.ops.object.bake(type="NORMAL" if normal else "EMIT", target="IMAGE_TEXTURES",
                                 normal_space="TANGENT", normal_r="POS_X", normal_g="POS_Y", normal_b="POS_Z",
                                 use_clear=True, use_selected_to_active=False, margin=0, uv_layer=src["uv"],
                                 save_mode="INTERNAL")
    if "FINISHED" not in status:
        raise B3DError("EXECUTION_FAILED", "Blender 烘焙未完成。", {"channel": channel})
    values = array("f", [0]) * (4*size[0]*size[1])
    image.pixels.foreach_get(values)
    if not any(values[3::4]):
        raise B3DError("MATERIAL_INVALID", "UV 未覆蓋任何取樣點。", {"channel": channel})
    scale = src["emission_cd_m2_per_unit"] if channel == "emission" else 1.
    return texture(channel, values, *size, scale=scale)


def run(job):
    src = job["selector"]
    scene, deps = open_copy(job)
    material, mesh, matrix = select_surface(scene, src)
    output, shader, links, omitted = inspect_graph(material, src)
    report = dict(scene=scene.name, entity_id=src["entity_id"], slot=src["slot"], uv=src["uv"],
                  frame=src["frame"], source_material_id=material_id(material), source_shader=shader,
                  version=bpy.app.version_string, dependencies=deps, source_nodes=links, omitted_links=omitted,
                  fixed_frame=True, view_independent=True, width=job["width"], height=job["height"],
                  channels=src["channels"], backend="cycles_cpu", first_row="v=0", texture_digests={})
    if "emission" in src["channels"]:
        report["emission_cd_m2_per_unit"] = src["emission_cd_m2_per_unit"]
    scene, layer, obj = isolate(src, mesh, matrix)
    nodes = [{"id": "uv", "op": "uv", "set": "UV0"}]
    surface = {"op": "surface", "id": "surface"}
    with bpy.context.temp_override(scene=scene, view_layer=layer, object=obj, active_object=obj,
                                   selected_objects=[obj], selected_editable_objects=[obj]):
        for key in src["channels"]:
            tex = bake_channel(material, output, shader, key, src, (job["width"], job["height"]), obj)
            report["texture_digests"][key] = hashlib.sha256(
                json.dumps(tex["pixels"], separators=(",", ":"), allow_nan=False).encode()).hexdigest()
            nodes.append(tex)
            if key == "normal":
                nodes.append({"id": "normal", "op": "tangent_normal", "data": tex["id"], "y": "+Y"})
            surface[key] = nodes[-1]["id"]
    nodes.append(surface)
    return dict(report=report, graph=dict(nodes=nodes, coverage=src.get("coverage", "opaque"), cutoff=src.get("cutoff", .5)))


if __name__ == "__main__":
    job_path, result_path = map(Path, sys.argv[sys.argv.index("--")+1:])
    try:
        reply = run(json.loads(job_path.read_bytes()))
        payload = json.dumps(reply, separators=(",", ":"), allow_nan=False)
    except Exception as exc:
        err = exc if isinstance(exc, B3DError) else B3DError("EXECUTION_FAILED", str(exc))
        payload = json.dumps({"error": {"code": err.code, "message": err.message, "details": err.details}})
    with result_path.open("x", encoding="utf-8") as stream:
        stream.write(payload)
