"""在 Blender 內執行合成及只讀輸出。每次輸出使用獨立子目錄。"""

from pathlib import Path
import tempfile

import bpy
from mathutils import Vector

from b3d import B3DError


def _require(ok, message):
    if not ok:
        raise B3DError("INVALID_ARGUMENT", message)


def _integer(value, low, high, name):
    _require(type(value) is int and low <= value <= high, f"{name} 須為 {low} 至 {high} 的整數")
    return value


def _compose(scene, p):
    exposure, glow = p.get("exposure", 0), p.get("glow", False)
    _require(type(exposure) in (int, float) and -10 <= exposure <= 10, "曝光值範圍為 -10 至 10")
    _require(type(glow) is bool, "glow 須為布林值")
    scene.use_nodes = True
    tree = scene.node_tree
    output = next((n for n in tree.nodes if n.type == 'COMPOSITE'), None)
    if output is None:
        output = tree.nodes.new("CompositorNodeComposite")
    socket = output.inputs["Image"]
    # 僅替換本功能安裝的末端節點，不移除其他合成來源。
    while socket.is_linked and socket.links[0].from_node.get("b3d_effect"):
        socket = socket.links[0].from_node.inputs[0]
    source = socket.links[0].from_socket if socket.is_linked else None
    if source is None:
        source = tree.nodes.new("CompositorNodeRLayers").outputs["Image"]
    for node in list(tree.nodes):
        if node.get("b3d_effect"):
            tree.nodes.remove(node)
    x, y = output.location
    for kind in (["Exposure", "Glare"] if glow else ["Exposure"]):
        node = tree.nodes.new("CompositorNode" + kind)
        node["b3d_effect"] = True
        node.location = (x, y)
        x += 250
        tree.links.new(source, node.inputs[0])
        if kind == "Exposure":
            node.inputs["Exposure"].default_value = exposure
        else:
            node.glare_type = 'FOG_GLOW'
        source = node.outputs[0]
    output.location.x = x
    tree.links.new(source, output.inputs["Image"])
    scene.render.use_compositing = True
    return {"exposure": exposure, "glow": glow}


def _frame_camera(scene, angle, focus):
    _require(isinstance(focus, list) and all(isinstance(i, str) for i in focus), "focus 須為物件名稱或 ID 陣列")
    requested = set(focus)
    points = []
    for obj in scene.objects:
        if obj.hide_render or obj.type not in {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META', 'VOLUME'}:
            continue
        keys = {obj.name, obj.get("b3d_id")}
        if focus and not keys.intersection(focus):
            continue
        requested.difference_update(keys)
        points.extend(obj.matrix_world @ Vector(v) for v in obj.bound_box)
    if requested:
        raise B3DError("NOT_FOUND", "找不到可取景物件", {"missing": sorted(requested)})
    _require(points, "場景中沒有可取景幾何")
    direction = Vector({"front": (0, -1, 0), "top": (0, 0, 1),
                        "perspective": (1, -1.6, 1)}[angle]).normalized()
    rotation = (-direction).to_track_quat('-Z', 'Y')
    if angle == 'top':
        rotation.identity()
    projected = [rotation.inverted() @ p for p in points]
    low, high = [Vector([fn(v[i] for v in projected) for i in range(3)]) for fn in (min, max)]
    size = high - low
    center = rotation @ ((low + high) / 2)
    aspect = scene.render.resolution_x / scene.render.resolution_y
    extent = max(size.x, size.y * aspect, 0.001) * 1.15
    data = bpy.data.cameras.new("B3D Preview")
    data.sensor_fit = 'HORIZONTAL'
    if angle == "perspective":
        data.lens = 60
        distance = extent * data.lens / data.sensor_width + size.z / 2
    else:
        data.type = 'ORTHO'
        data.ortho_scale = extent
        distance = extent + size.z
    data.clip_start = max(distance * 0.00001, 0.000001)
    data.clip_end = max(10, distance * 5)
    camera = bpy.data.objects.new(data.name, data)
    scene.collection.objects.link(camera)
    camera.location = center + direction * distance
    camera.rotation_euler = rotation.to_euler()
    scene.camera = camera
    return camera


def _artifacts(folder, fmt, count=1):
    files = sorted(folder.iterdir())
    primary = [f for f in files if f.suffix.lower() == "." + fmt]
    if len(primary) != count or any(not f.is_file() or f.stat().st_size == 0 for f in files):
        raise B3DError("EXECUTION_FAILED", "輸出格式或檔案數量不符", {"expected": count, "format": fmt})
    return {"path": str(primary[0]), "format": fmt, "files": [str(f) for f in files]}


def _export(folder, fmt):
    _require(fmt in ("glb", "obj"), "format 須為 glb 或 obj")
    path = str(folder / ("model." + fmt))
    if fmt == "glb":
        status = bpy.ops.export_scene.gltf(filepath=path, export_format='GLB',
                                           export_animations=True, export_extras=True,
                                           export_cameras=True, export_lights=True)
    else:
        status = bpy.ops.wm.obj_export(filepath=path, export_materials=True)
    if "FINISHED" not in status:
        raise B3DError("EXECUTION_FAILED", "模型匯出失敗")
    return _artifacts(folder, fmt)


def _render(scene, p, folder, animation, temporary):
    angle = p.get("angle", "camera" if scene.camera else "perspective")
    _require(angle in ("front", "top", "camera", "perspective"), "未知取景類型")
    fmt = p.get("format", "mp4") if animation else "png"
    _require(fmt in ("mp4", "png"), "format 須為 mp4 或 png")
    width = _integer(p.get("width", 960), 16, 16384, "width")
    height = _integer(p.get("height", 640), 16, 16384, "height")
    samples = _integer(p.get("samples", 8), 1, 4096, "samples")
    alpha = p.get("transparent", False)
    _require(type(alpha) is bool, "transparent 須為布林值")
    if fmt == "mp4":
        _require(not alpha and width % 2 == height % 2 == 0, "MP4 需要偶數寬高與不透明背景")
    if animation:
        start = _integer(p.get("start", scene.frame_start), 0, 1048574, "start")
        end = _integer(p.get("end", scene.frame_end), start, 1048574, "end")
    else:
        start = end = _integer(p.get("frame", scene.frame_current), -1048574, 1048574, "frame")
    scene.frame_set(start)
    if animation:
        scene.frame_end = end
        scene.frame_start = start
        scene.frame_step = 1
    r = scene.render
    r.engine = 'CYCLES'
    r.resolution_x, r.resolution_y, r.resolution_percentage = width, height, 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1
    r.use_border = False
    r.use_sequencer = False
    r.film_transparent = alpha
    r.use_file_extension = True
    scene.cycles.device = 'CPU'
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    r.use_persistent_data = animation
    if scene.use_nodes:
        for node in scene.node_tree.nodes:
            if node.type == 'OUTPUT_FILE':
                raise B3DError("PERMISSION_DENIED", "不允許合成器向額外路徑輸出檔案")
            if node.type == 'R_LAYERS':
                node.scene = scene
    if angle == "camera":
        _require(scene.camera is not None, "場景尚未指定攝影機")
        _require(not p.get("focus"), "使用場景相機時不可指定自動取景範圍")
    else:
        temporary.append(_frame_camera(scene, angle, p.get("focus", [])))
    if not any(o.type == "LIGHT" and not o.hide_render for o in scene.objects):
        sun = bpy.data.lights.new("B3D Key", 'SUN')
        sun.energy = 3
        sun.angle = 0.15
        obj = bpy.data.objects.new("B3D Key", sun)
        obj.rotation_euler = (0.65, -0.45, -0.2)
        scene.collection.objects.link(obj)
        temporary.append(obj)
        if scene.world is None:
            scene.world = bpy.data.worlds.new("B3D Preview Fill")
            scene.world.color = (0.42, 0.48, 0.55)
    if fmt == "mp4":
        r.image_settings.file_format = 'FFMPEG'
        r.ffmpeg.format = 'MPEG4'
        r.ffmpeg.codec = 'H264'
        r.ffmpeg.audio_codec = 'NONE'
        r.ffmpeg.constant_rate_factor = 'HIGH'
    else:
        r.image_settings.file_format = 'PNG'
        r.image_settings.color_mode = 'RGBA' if alpha else 'RGB'
    r.filepath = str(folder / ("animation_" if animation else "frame.png"))
    status = bpy.ops.render.render(scene=scene.name, animation=animation, write_still=not animation)
    if "FINISHED" not in status:
        raise B3DError("EXECUTION_FAILED", "渲染未完成")
    result = _artifacts(folder, fmt, end - start + 1 if fmt == "png" else 1)
    return dict(result, angle=angle, width=width, height=height, samples=samples,
                camera=scene.camera.name, start=start, end=end, fps=r.fps / r.fps_base)


def execute(step: dict, directory: Path) -> dict:
    scene = bpy.context.scene
    op, p = step["operation"], step["parameters"]
    if op == "composite.setup":
        return _compose(scene, p)
    folder = Path(tempfile.mkdtemp(dir=directory.resolve(), prefix="output_"))
    frame, subframe = scene.frame_current, scene.frame_subframe
    window = bpy.context.window
    duplicate = None
    temporary = []
    try:
        if op == "export.scene":
            return _export(folder, p.get("format", "glb"))
        _require(op in ("render.image", "render.animation"), "未知輸出操作")
        # 背景渲染器從活動視窗的場景取得影格，即使明示 render(scene=...)。
        first = (_integer(p.get("frame", frame), -1048574, 1048574, "frame")
                 if op == "render.image" else _integer(p.get("start", scene.frame_start), 0, 1048574, "start"))
        scene.frame_set(first)
        duplicate = scene.copy()
        if window:
            window.scene = duplicate
        return _render(duplicate, p, folder, op == "render.animation", temporary)
    finally:
        if window and window.scene != scene:
            window.scene = scene
        for obj in temporary:
            data = obj.data
            blocks = bpy.data.cameras if obj.type == "CAMERA" else bpy.data.lights
            bpy.data.objects.remove(obj, do_unlink=True)
            blocks.remove(data)
        if duplicate is not None:
            fill = duplicate.world if scene.world is None else None
            bpy.data.scenes.remove(duplicate)
            if fill is not None:
                bpy.data.worlds.remove(fill)
        scene.frame_set(frame, subframe=subframe)
