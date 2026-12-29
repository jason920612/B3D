"""僅載入當前步驟所需的 Blender 處理器。"""

from importlib import import_module
from pathlib import Path

from .native import GROUPS, validate_step


_HANDLERS = {op: f"b3d.creative_{group}" for group, specs in GROUPS.items() for op in specs}


def execute(step: dict, directory: Path) -> dict:
    checked = validate_step(step)
    handler = import_module(_HANDLERS[checked["operation"]])
    return handler.execute(checked, directory)
