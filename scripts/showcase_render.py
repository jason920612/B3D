"""Blender 4.5 內執行的展示用攝影及 MP4 輸出。"""

import json
from pathlib import Path
import sys

import bpy


def device():
    prefs = bpy.context.preferences.addons["cycles"].preferences
    try:
        prefs.compute_device_type = "OPTIX"
        prefs.refresh_devices()
        for item in prefs.devices:
            item.use = item.type == "OPTIX"
        return [item.name for item in prefs.devices if item.use]
    except (RuntimeError, TypeError):
        return []


def main():
    path, mode = sys.argv[sys.argv.index("--") + 1:]
    out = Path(path)
    draft = mode == "draft"
    scene = bpy.context.scene
    if not scene.camera:
        scene.camera = bpy.data.objects.get("Studio")
    if not scene.camera:
        raise RuntimeError("找不到拍攝用攝影機")
    rnd = scene.render
    rnd.engine = "CYCLES"
    rnd.resolution_percentage = 100
    rnd.resolution_x, rnd.resolution_y = (800, 500) if draft else (1600, 1000)
    rnd.pixel_aspect_x = rnd.pixel_aspect_y = 1
    rnd.film_transparent = False
    rnd.fps, rnd.fps_base = 24, 1
    scene.frame_start, scene.frame_end, scene.frame_step = 1, 96, 1
    scene.frame_set(1)
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.view_settings.exposure = 0.2
    scene.world = scene.world or bpy.data.worlds.new("Studio")
    scene.world.use_nodes = True
    bg = next(n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs[0].default_value = (0.58, 0.72, 0.85, 1)
    bg.inputs[1].default_value = 0.42
    rnd.image_settings.file_format = "PNG"
    rnd.image_settings.color_mode = "RGB"
    rnd.image_settings.color_depth = "8"
    rnd.use_file_extension = True
    rnd.filepath = "//frames/"
    cycles = scene.cycles
    cycles.max_bounces = 5
    cycles.diffuse_bounces = 3
    cycles.glossy_bounces = 3
    cycles.use_denoising = True
    cycles.samples = 64
    cycles.denoiser = "OPENIMAGEDENOISE"
    for screen in bpy.data.screens:
        for area in screen.areas:
            if area.type == "VIEW_3D":
                view = area.spaces.active
                view.region_3d.view_perspective = "CAMERA"
                view.region_3d.view_camera_zoom = 4
                view.overlay.show_overlays = False
                view.shading.type = "SOLID"
                view.shading.color_type = "MATERIAL"
    if not draft:
        bpy.ops.wm.save_as_mainfile(filepath=str(out / "showcase.blend"), compress=True)
    gpu = device()
    cycles.device = "GPU" if gpu else "CPU"
    rnd.use_persistent_data = True
    cycles.samples = 8 if draft else (64 if gpu else 16)
    if gpu and draft:
        cycles.denoiser = "OPTIX"
    rnd.filepath = str(out / "preview.png")
    bpy.ops.render.render(write_still=True)
    report = {"device": gpu or ["CPU"], "camera": scene.camera.name,
              "resolution": [rnd.resolution_x, rnd.resolution_y], "mode": mode}
    if not draft:
        rnd.resolution_x, rnd.resolution_y = (1280, 800) if gpu else (960, 600)
        cycles.samples = 20 if gpu else 4
        if gpu:
            cycles.denoiser = "OPTIX"
        rnd.image_settings.file_format = "FFMPEG"
        rnd.ffmpeg.format = "MPEG4"
        rnd.ffmpeg.codec = "H264"
        rnd.ffmpeg.constant_rate_factor = "PERC_LOSSLESS"
        rnd.ffmpeg.audio_codec = "NONE"
        rnd.filepath = str(out / "motion.mp4")
        rendered = []
        def record_frame(scene, *_):
            rendered.append(scene.frame_current)
        bpy.app.handlers.render_post.append(record_frame)
        try:
            bpy.ops.render.render(animation=True)
        finally:
            bpy.app.handlers.render_post.remove(record_frame)
        if rendered != list(range(scene.frame_start, scene.frame_end + 1)):
            raise RuntimeError(f"影格輸出不完整：{rendered!r}")
        report.update(frames=len(rendered), fps=rnd.fps, video_resolution=[rnd.resolution_x, rnd.resolution_y])
    (out / "render.json").write_text(json.dumps(report), encoding="utf8")


main()
