"""在世界規劃時解析已安裝的 mesh-v1 節點，凍結輸入、原始碼及網格。"""
import hashlib
from pathlib import Path
import re

from . import B3DError, city, tool_registry, tool_runtime

SCRIPT = Path(__file__).with_name("world_tool_blender.py")


def _adapter():
    return "world-tools:" + hashlib.sha256(SCRIPT.read_bytes()).hexdigest()


def _require(ok, path):
    if not ok:
        raise B3DError("INVALID_ARGUMENT", "世界工具節點或參數無效。", {"path": path})


def _city(source):
    data = dict(source)
    data.pop("world_tools", None)
    params = data["parameters"]
    base = {"population", "sun_angle"}
    data["parameters"] = {k: params[k] for k in base if k in params}
    for key in params.keys() - base:
        p = params[key]
        valid = isinstance(p, dict) and p.keys() == {"type", "unit", "min", "max", "value"}
        _require(valid and p["type"] in ("number", "integer") and isinstance(p["unit"], str)
                 and p["unit"] and re.fullmatch("[A-Za-z][A-Za-z0-9_]*", key)
                 and all(type(p[k]) in (int, float) and abs(p[k]) <= 1e12
                         and (p["type"] != "integer" or type(p[k]) is int)
                         for k in ("min", "max", "value"))
                 and p["min"] <= p["value"] <= p["max"], "parameters." + key)
    return data


def _inputs(node, params, used):
    values = {}
    for k, v in node["inputs"].items():
        if isinstance(v, dict):
            _require(v.keys() == {"param"} and isinstance(v["param"], str)
                     and v["param"] in params, node["id"] + ".inputs." + k)
            used.add(v["param"])
            v = params[v["param"]]["value"]
        values[k] = v
    return values


def evaluate(root, source, prior=None):
    nodes = source.get("world_tools", [])
    _require(isinstance(nodes, list) and len(nodes) <= 256, "world_tools")
    model = city.evaluate(_city(source), prior)
    used, meshes, locks = {"population", "sun_angle"}, [], {}
    old = {n["id"]: n for n in (prior or {}).get("world_tools", [])}
    packages = {}
    adapter = _adapter()
    size = 0
    for i, node in enumerate(nodes):
        _require(isinstance(node, dict) and {"id", "op", "inputs"} <= node.keys()
                 and node.keys() <= {"id", "op", "inputs", "color"}
                 and isinstance(node["op"], str) and "@" in node["op"]
                 and isinstance(node["id"], str) and re.fullmatch("[a-zA-Z][a-zA-Z0-9_-]*", node["id"])
                 and node["id"] not in locks and isinstance(node["inputs"], dict),
                 f"world_tools[{i}]")
        spec, key = node["op"], node["id"]
        color = node.get("color", "#219785")
        _require(isinstance(color, str) and re.fullmatch("#[0-9a-fA-F]{6}", color), key + ".color")
        identity = f"{source['id']}/tools/{key}"
        previous = old.pop(identity, None)
        if previous and previous["spec"] == spec:
            package = tool_registry.pinned(root, spec, previous["digest"],
                                           lock_digest=previous["lock"]["digest"])
        else:
            if spec not in packages:
                packages[spec] = tool_registry.resolve(root, spec)
            package = packages[spec]
        values = _inputs(node, source["parameters"], used)
        inputs = tool_runtime.validate_inputs(package["manifest"], values)
        signature = tool_registry._digest([package["lock"], inputs, "mesh-v1"])
        if previous and previous["signature"] == signature:
            mesh = previous["mesh"]
            model["cache"]["reused"].append("tools/" + key)
        else:
            mesh = tool_runtime.evaluate(package["manifest"], inputs)
            model["cache"]["evaluated"].append("tools/" + key)
        size += len(mesh["vertices"]) + len(mesh["faces"])
        if size > 400000:
            raise B3DError("RESOURCE_EXHAUSTED", "工具頂點與面合計上限為 400000。")
        meta = {"id": identity, "spec": spec, "input": inputs, "digest": package["digest"],
                "lock": package["lock"], "mesh_digest": tool_registry._digest(mesh),
                "adapter_id": adapter, "color": color, "area": mesh["area"], "signature": signature}
        locks[key] = meta
        meshes.append({**meta, "mesh": mesh})
        if not previous or previous["mesh_digest"] != meta["mesh_digest"] or previous["color"] != color:
            model["changes"]["modified" if previous else "added"].append(identity)
            model["affected"].append("tools/" + key)
    _require(not (source["parameters"].keys() - used), "parameters")
    for removed in sorted(old):
        model["changes"]["removed"].append(removed)
        model["affected"].append("tools/" + removed.rsplit("/", 1)[1])
    if meshes:
        model["world_tools"] = meshes
        model["lock"]["world_tools"] = locks
        model["summary"]["world_tools"] = len(meshes)
    return model


def verify(db, model):
    """受理和發布時核對原始套件。切換啟用版不應改動已受理的精確版本。"""
    adapter = _adapter()
    for node in model.get("world_tools", []):
        name, version, _ = tool_registry._spec(db, node["spec"])
        lock = tool_registry._lock(db, name, version)
        tool_registry._check(lock)
        if (lock != node["lock"] or node["adapter_id"] != adapter or
                node["mesh_digest"] != tool_registry._digest(node["mesh"])):
            raise B3DError("REVISION_CONFLICT", "世界工具、裝配器或幾何已變更，請重新規劃。",
                           {"node": node["id"]})
