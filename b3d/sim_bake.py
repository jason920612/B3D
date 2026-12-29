"""將模擬結果轉為單次提交的場景步驟，失敗時保留原有版本。"""

from hashlib import sha256
from math import isfinite
from pathlib import Path

from . import B3DError


def _frames(samples, name, start, end):
    if not isinstance(samples, list) or len(samples) != end - start + 1 or not samples:
        raise B3DError("INVALID_ARGUMENT", "模擬軌跡未涵蓋整段時間。", {"name": name})
    frames = []
    for frame, sample in enumerate(samples, start):
        xyz = sample.get("location") if isinstance(sample, dict) else None
        if (not isinstance(xyz, (tuple, list)) or len(xyz) != 3
                or not all(type(v) in (int, float) and isfinite(v) for v in xyz)
                or sample.get("frame") != frame):
            raise B3DError("INVALID_ARGUMENT", "模擬軌跡位置或影格順序無效。",
                           {"name": name, "frame": frame})
        frames.append({"frame": frame, "location": list(xyz)})
    return frames


def _steps(result, create_bodies):
    config = result["config"]
    start, end = config["start"], config["end"]
    steps = []
    for body in config["bodies"]:
        name = body["name"]
        frames = _frames(result["tracks"].get(name), name, start, end)
        if create_bodies:
            # 保持材質名稱短且固定，避免長物件名稱被 Blender 截斷後互相覆蓋。
            material = "B3D.Sphere." + sha256(name.encode("utf-8")).hexdigest()[:20]
            steps.extend([
                {"operation": "mesh.sphere", "parameters": {
                    "name": name, "radius": body["radius"], "location": frames[0]["location"],
                }},
                {"operation": "material.create", "parameters": {
                    "name": material, "color": body["color"], "object": name,
                }},
            ])
        steps.append({"operation": "animation.track", "parameters": {
            "name": name, "frames": frames, "interpolation": "LINEAR",
            "replace_location": True,
        }})
    # 在最後切回起點，讓匯出的場景取樣自本次提交的動畫。
    steps.append({"operation": "animation.timeline", "parameters": {
        "start": start, "end": end, "fps": config["fps"], "frame": start,
    }})
    return steps


def bake(root: Path, scene_id: str, result: dict, *,
         base_revision=None, create_bodies=True, provenance=None) -> dict:
    """新增球體，或只替換同名物件的位置動畫，保留旋轉、尺度與材質。"""
    if not isinstance(create_bodies, bool):
        raise B3DError("INVALID_ARGUMENT", "create_bodies 必須是布林值。")
    steps = _steps(result, create_bodies)
    from . import studio
    return studio.apply(root, scene_id, steps, base_revision=base_revision, provenance=provenance)
