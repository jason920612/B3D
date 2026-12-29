"""P09 場景操作入口。僅在 Blender 工作程序載入 bpy。"""

from pathlib import Path
from tempfile import TemporaryDirectory

from . import B3DError
from .creative_commands_api import COMMANDS as API
from .creative_commands_mesh import COMMANDS as MESH
from .creative_commands_motion import COMMANDS as MOTION
from .creative_commands_render import COMMANDS as RENDER
from .creative_commands_road import COMMANDS as ROAD


GROUPS = {"api": API, "mesh": MESH, "motion": MOTION, "render": RENDER, "road": ROAD}
COMMANDS = {op: spec for group in GROUPS.values() for op, spec in group.items()}
READ_ONLY = frozenset(op for op, spec in COMMANDS.items() if not spec["writes"])
_OBJECT_TARGET = {"api.get", "api.set", "api.call", "mesh.bevel", "select.faces",
                  "spatial.place", "spatial.distance", "material.assign", "animation.track"}


def validate_step(step):
    """限制直接 CLI、scene.run、工具與模擬使用相同的命令與參數。"""
    if not isinstance(step, dict) or not isinstance(step.get("operation"), str):
        raise B3DError("INVALID_ARGUMENT", "步驟必須指定 operation。")
    op = step["operation"]
    spec = COMMANDS.get(op)
    if not spec:
        raise B3DError("INVALID_ARGUMENT", "不是已登錄的場景操作。", {"operation": op})
    p = step.get("parameters", {})
    if not isinstance(p, dict):
        raise B3DError("INVALID_ARGUMENT", "parameters 必須是物件。")
    targets = step.get("targets", [])
    if targets:
        if (op not in _OBJECT_TARGET or not isinstance(targets, list) or len(targets) != 1
                or not isinstance(targets[0], str) or not targets[0].strip()):
            raise B3DError("INVALID_ARGUMENT", "此步驟不接受所給的物件目標。", {"operation": op})
        if "name" in p and p["name"] != targets[0]:
            raise B3DError("INVALID_ARGUMENT", "步驟的 targets 與 name 指向不同物件。")
        p = {**p, "name": targets[0]}
    extra = sorted(p.keys() - spec["params"].keys())
    missing = sorted(set(spec.get("required", ())) - p.keys())
    if missing or extra:
        raise B3DError("INVALID_ARGUMENT", "場景步驟參數不符合操作定義。",
                       {"operation": op, "missing": missing, "unknown": extra})
    return {"operation": op, "parameters": p, "targets": targets}


def dispatch(root: Path, request: dict) -> dict:
    from . import studio

    op = request["operation"]
    capture = op == "view.capture"
    step = validate_step({"operation": "render.image" if capture else op,
                          "parameters": request.get("parameters", {})})
    targets = request.get("targets", [])
    if not targets and op in ("api.coverage", "api.describe"):
        with TemporaryDirectory(prefix="b3d-coverage-") as folder:
            data = studio.run_blender("coverage", [step], Path(folder), readonly=True)
        return data["results"][0]
    if len(targets) != 1 or not isinstance(targets[0], str) or not targets[0]:
        raise B3DError("INVALID_ARGUMENT", "請用 --scene 指定一個場景。")
    result = studio.apply(root, targets[0], [step], base_revision=request.get("base_revision"))
    if capture:
        image = result["results"][0]
        return {**result, "path": image["path"], "angle": image["angle"], "preview": image["path"]}
    return result
