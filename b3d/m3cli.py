"""模組化操作目錄，僅載入套件內的純資料宣告，無須啟動 Blender。"""
import json
import shlex
from importlib import import_module
from pathlib import Path


COMMANDS = {}
PROVIDERS = {}
for _provider in ("studio", "creative", "native", "tool", "workflow", "sim", "forge",
                  "engine_install", "migration", "m5cli", "game"):
    for _path in sorted(Path(__file__).parent.glob(f"{_provider}_commands*.py")):
        _module = import_module(f".{_path.stem}", __package__)
        for _op, _item in _module.COMMANDS.items():
            if _op in COMMANDS:
                raise ValueError(f"操作名稱重複 {_op}")
            COMMANDS[_op] = _item
            PROVIDERS[_op] = _provider


def infer(value):
    return {"type": {str: "string", dict: "object", list: "array", int: "integer",
                     float: "number", bool: "boolean", type(None): "null"}[type(value)]}


def parameters(op):
    item = COMMANDS[op]
    schema = {k: infer(v) for k, v in item.get("params", {}).items()}
    schema.update(item.get("schema", {}))
    return schema


def usage(op, item):
    tokens = op.split(".")
    target = item.get("target")
    if target == "scene" and not (op.startswith("game.") and "scene" in parameters(op)):
        tokens.append("--scene")
    if target:
        tokens.append(item.get("example_target", "Studio"))
    if op.startswith("game.") and item.get("base_revision") == "required":
        tokens.extend(["--base-revision", "rev_01"])
    positional = item.get("positional")
    params = item.get("params", {})
    if positional in params:
        tokens.append(str(params[positional]))
    for k, v in params.items():
        if k == positional:
            continue
        tokens.append("--" + k.replace("_", "-"))
        tokens.append(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, separators=(",", ":")))
    return shlex.join(tokens)
