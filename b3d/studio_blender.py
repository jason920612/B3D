"""Blender 背景程序入口。單次處理整份場景變更，僅輸出候選檔。"""

import json
import sys
from pathlib import Path
from uuid import uuid4

import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError


def _objects(scene, readonly):
    items = []
    seen = set()
    for obj in scene.objects:
        uid = obj.get("b3d_id")
        if not uid and not readonly and not obj.library:
            uid = "obj_" + uuid4().hex
            obj["b3d_id"] = uid
        if uid:
            if not isinstance(uid, str) or uid in seen:
                raise B3DError("INVALID_ARGUMENT", "物件識別碼無效或重複。", {"name": obj.name})
            seen.add(uid)
        item = {
            "id": uid or obj.name,
            "name": obj.name,
            "type": obj.type,
            "location": list(obj.location),
            "rotation": list(obj.rotation_euler),
            "scale": list(obj.scale),
            "dimensions": list(obj.dimensions),
            "materials": [s.material.name if s.material else None for s in obj.material_slots],
        }
        if obj.type == "MESH":
            item.update(vertices=len(obj.data.vertices), faces=len(obj.data.polygons))
        items.append(item)
    return sorted(items, key=lambda obj: obj["name"])


def _execute(data):
    directory = Path(data["directory"]).resolve(strict=True)
    readonly = data["readonly"]
    if data["create"]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene
        scene.name = data["scene_id"]
        scene["b3d_id"] = data["scene_id"]
        scene.unit_settings.system = "METRIC"
        scene.unit_settings.scale_length = 1.0
        scene.unit_settings.length_unit = "METERS"

    results = []
    if data["steps"]:
        from b3d.native_ops import execute

        for index, step in enumerate(data["steps"]):
            try:
                result = execute(step, directory)
                bpy.context.view_layer.update()
                results.append(result)
            except Exception as exc:
                info = {"step_index": index, "operation": step["operation"]}
                if isinstance(exc, B3DError):
                    info.update(exc.details)
                    raise B3DError(exc.code, exc.message, info, exc.retryable) from exc
                raise B3DError("EXECUTION_FAILED", str(exc), info) from exc

    scene = bpy.context.scene
    bpy.context.view_layer.update()
    payload = {
        "scene_id": data["scene_id"],
        "objects": _objects(scene, readonly),
        "results": results,
        "frame_start": scene.frame_start,
        "frame_end": scene.frame_end,
        "frame_current": scene.frame_current,
        "fps": scene.render.fps / scene.render.fps_base,
        "camera": scene.camera.name if scene.camera else None,
    }
    if not readonly:
        blend = directory / "scene.blend"
        if blend.exists():
            raise B3DError("REVISION_CONFLICT", "場景候選檔已存在，拒絕覆寫。")
        written = bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
        if "FINISHED" not in written:
            raise B3DError("EXECUTION_FAILED", "Blender 未能保存場景。")
    return payload


def main():
    source, output = map(Path, sys.argv[sys.argv.index("--") + 1:])
    try:
        payload = _execute(json.loads(source.read_text(encoding="utf-8")))
        text = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    except Exception as exc:
        error = exc if isinstance(exc, B3DError) else B3DError("EXECUTION_FAILED", str(exc))
        text = json.dumps({"error": {"code": error.code, "message": error.message,
                                     "details": error.details, "retryable": error.retryable}},
                          ensure_ascii=False, allow_nan=False)
    with output.open("x", encoding="utf-8") as file:
        file.write(text)


if __name__ == "__main__":
    main()
