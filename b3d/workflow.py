"""宣告式網格工作流。各步驟只產生暫存資料，由呼叫者一次提交完整場景。"""

from contextlib import closing
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter
import hashlib
import json
import math
from pathlib import Path
import re

from . import B3DError, store, tool_registry, tool_runtime


def _require(condition, message, **details):
    if not condition:
        raise B3DError("INVALID_ARGUMENT", message, details)


def _permissions(data):
    requested = data.get("permissions", [])
    _require(isinstance(requested, list) and all(isinstance(p, str) for p in requested),
             "permissions 必須是字串陣列。")
    denied = sorted(set(requested) - {"input.read", "output.stage"})
    if denied:
        raise B3DError("PERMISSION_DENIED", "工作流無權使用指定能力。", {"permissions": denied})


def _hash(value):
    raw = json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _bind(bindings, inputs, dependencies, outputs=None):
    resolved = {}
    for field, value in bindings.items():
        if isinstance(value, dict):
            if set(value) == {"input"}:
                key = value["input"]
                _require(_text(key) and key in inputs, "缺少工作流輸入。", input=key)
                value = inputs[key]
            elif set(value) == {"from"} and _text(value["from"]):
                source, _, port = value["from"].rpartition(".")
                _require(source and port == "area", "只支援網格面積輸出埠。", field=field)
                dependencies.add(source)
                if outputs is None:
                    value = None
                else:
                    value = outputs[source]["area"]
            else:
                raise B3DError("INVALID_ARGUMENT", "輸入綁定格式錯誤。", {"field": field})
        resolved[field] = value
    return resolved


def plan(root: Path, definition: dict, inputs: dict) -> dict:
    """先驗證圖及所有權限，固定整份清單、輸入與工具版本。"""
    _require(isinstance(definition, dict) and _text(definition.get("id"))
             and isinstance(inputs, dict), "工作流需提供 id、定義及輸入物件。")
    _permissions(definition)
    _require(not set(definition) - {"id", "steps", "permissions", "seams"}, "未知的工作流欄位。")
    steps = definition.get("steps")
    _require(isinstance(steps, list) and steps, "工作流缺少步驟。")
    if len(steps) > 256:
        raise B3DError("RESOURCE_EXHAUSTED", "單一網格工作流上限為 256 步。")
    graph, names, args = {}, set(), {}
    for step in steps:
        _require(isinstance(step, dict), "步驟必須是物件。")
        _permissions(step)
        _require(not set(step) - {"id", "tool", "inputs", "name", "after", "permissions"},
                 "未知的步驟欄位。")
        sid = step.get("id")
        _require(_text(sid) and re.fullmatch(r"[\w-]+", sid) and sid not in graph,
                 "步驟 ID 無效或重複。", step=sid)
        name = step.get("name", sid)
        _require(_text(name) and name not in names and _text(step.get("tool")),
                 "缺少工具或網格名稱無效、重複。", step=sid)
        names.add(name)
        after = step.get("after", [])
        bindings = step.get("inputs", {})
        _require(isinstance(after, list) and all(_text(v) for v in after)
                 and isinstance(bindings, dict), "步驟相依或輸入格式錯誤。", step=sid)
        graph[sid] = set(after)
        args[sid] = _bind(bindings, inputs, graph[sid])
    missing = set().union(*graph.values()) - graph.keys()
    _require(not missing, "引用不存在的步驟。", missing=sorted(missing))
    try:
        order = list(TopologicalSorter({k: sorted(v) for k, v in graph.items()}).static_order())
    except CycleError as exc:
        raise B3DError("INVALID_ARGUMENT", "工作流依賴循環。", {"cycle": exc.args[1]}) from exc
    seams = definition.get("seams", [])
    _require(isinstance(seams, list), "seams 必須是陣列。")
    for seam in seams:
        _require(isinstance(seam, dict) and not set(seam) - {"left", "right", "tolerance"}
                 and all(_text(seam.get(k)) and seam[k] in graph for k in ("left", "right"))
                 and seam["left"] != seam["right"], "道路接縫指定的步驟無效。")
        tol = seam.get("tolerance", 0.001)
        _require(type(tol) in (int, float) and 0 <= tol < math.inf, "接縫容差必須為有限非負數。")
    packages, resolved = {}, {}
    for step in steps:
        sid, spec = step["id"], step["tool"]
        if spec not in resolved:
            resolved[spec] = tool_registry.resolve(root, spec, active=True)
        package = packages[sid] = resolved[spec]
        manifest = package["manifest"]
        _permissions(manifest)
        # 面積要等上游完成才有數值，先確認其接收端是浮點數，其他參數仍先驗證。
        dynamic = {k for k, v in step.get("inputs", {}).items()
                   if isinstance(v, dict) and "from" in v}
        schema = manifest["inputs"]
        for field in dynamic:
            _require(schema["properties"].get(field, {}).get("type") == "number",
                     "面積輸出必須綁定至數值欄位。", step=sid, field=field)
        static_schema = {**schema,
                         "properties": {k: v for k, v in schema["properties"].items() if k not in dynamic},
                         "required": [k for k in schema["required"] if k not in dynamic]}
        tool_runtime.validate_inputs({"inputs": static_schema},
                                     {k: v for k, v in args[sid].items() if k not in dynamic})
    result = deepcopy({"id": definition["id"], "definition": definition, "inputs": inputs,
                       "packages": packages, "order": order})
    return {**result, "digest": _hash(result)}


def _mesh(db, package, inputs):
    manifest = package["manifest"]
    args = tool_runtime.validate_inputs(manifest, inputs)
    if not manifest.get("deterministic"):
        return tool_runtime.evaluate(manifest, args), False
    key = _hash(["mesh-v1", package["digest"], package["lock"], args])
    row = db.execute("SELECT payload, checksum FROM workflow_meshes WHERE key=?", (key,)).fetchone()
    if row and hashlib.sha256(row[0].encode()).hexdigest() == row[1]:
        return json.loads(row[0]), True
    mesh = tool_runtime.evaluate(manifest, args)
    payload = json.dumps(mesh, allow_nan=False, separators=(",", ":"))
    db.execute("INSERT OR REPLACE INTO workflow_meshes VALUES (?,?,?)",
               (key, payload, hashlib.sha256(payload.encode()).hexdigest()))
    return mesh, False


def run(root: Path, plan: dict) -> dict:
    """以計畫內的版本求值。確認所有接縫後才回傳可提交的網格。"""
    snapshot = deepcopy(plan)
    digest = snapshot.pop("digest", None)
    _require(_hash(snapshot) == digest, "工作流計畫已變更，請重新規劃。")
    data = snapshot["definition"]
    _permissions(data)
    steps = {step["id"]: step for step in data["steps"]}
    packages = snapshot["packages"]
    for sid, step in steps.items():
        _permissions(step)
        pkg = packages[sid]
        manifest = pkg["manifest"]
        _permissions(manifest)
        spec = f"{manifest['id']}@{manifest['version']}"
        saved = tool_registry.pinned(root, spec, pkg["digest"], lock_digest=pkg["lock"]["digest"])
        _require(saved["manifest"] == manifest and saved["lock"] == pkg["lock"],
                 "鎖定的工具內容有異。", step=sid)
    outputs, hits, checks = {}, [], []
    geometry_size = 0
    with closing(store.connect(root)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS workflow_meshes "
                   "(key TEXT PRIMARY KEY, payload TEXT NOT NULL, checksum TEXT NOT NULL)")
        for sid in snapshot["order"]:
            step = steps[sid]
            args = _bind(step.get("inputs", {}), snapshot["inputs"], set(), outputs)
            mesh, hit = _mesh(db, packages[sid], args)
            geometry_size += len(mesh["vertices"]) + len(mesh["faces"])
            if geometry_size > 400000:
                raise B3DError("RESOURCE_EXHAUSTED", "單一工作流的頂點與面合計上限為 400000。")
            if hit:
                hits.append(sid)
            outputs[sid] = {**mesh, "name": step.get("name", sid)}
    for seam in data.get("seams", []):
        left = outputs[seam["left"]]["vertices"][-2:]
        right = outputs[seam["right"]]["vertices"][:2]
        gap = max(math.dist(a, b) for a, b in zip(left, right))
        _require(gap <= seam.get("tolerance", 0.001), "道路接縫超出容差。", seam=seam, gap=gap)
        checks.append({**seam, "gap": gap})
    return {"meshes": list(outputs.values()), "cache_hits": hits, "seams": checks}
