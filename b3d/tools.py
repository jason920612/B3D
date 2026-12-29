"""工作空間工具入口。工具只計算網格，發布由宿主選擇並驗證目標。"""
from contextlib import closing
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from . import B3DError, store


def _digest(data):
    return "sha256:" + hashlib.sha256(store._encode(data).encode()).hexdigest()


def _read(path):
    from .cli import decode

    path = Path(path)
    if path.is_dir():
        path = path / "manifest.json"
    try:
        with path.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise B3DError("RESOURCE_EXHAUSTED", "工具或工作流定義上限為 1 MiB。")
        obj = decode(raw)
    except OSError as e:
        raise B3DError("NOT_FOUND", "無法讀取工具或工作流。", {"path": str(path)}) from e
    except (ValueError, RecursionError) as e:
        raise B3DError("INVALID_ARGUMENT", "無效的工具或工作流檔案。") from e
    if not isinstance(obj, dict):
        raise B3DError("INVALID_ARGUMENT", "工具與工作流定義必須是 JSON 物件。")
    return obj


def _create(spec, path):
    from .tool_runtime import validate

    name, _, version = spec.partition("@")
    manifest = {
        "manifest_version": "1.0", "kind": "tool", "id": name,
        "version": version or "1.0.0", "description": "以邊長生成一個正方形。",
        "runtime": "mesh-v1", "deterministic": True,
        "requires": {"capabilities": ["mesh.create"], "packages": {}},
        "permissions": ["input.read", "output.stage"],
        "inputs": {"type": "object", "required": ["size"], "additionalProperties": False,
                   "properties": {"size": {"type": "number", "exclusiveMinimum": 0}}},
        "outputs": {"type": "object", "required": ["vertices", "faces", "area"], "additionalProperties": False,
                    "properties": {"vertices": {"type": "array"}, "faces": {"type": "array"},
                                   "area": {"type": "number"}}},
        "program": {"vertex_count": 4, "vertex": [["*", "size", ["%", "i", 2]],
                    ["*", "size", ["floor", ["/", "i", 2]]], 0],
                    "face_count": 1, "face": [0, 1, 3, 2]},
        "examples": [{"size": 2}],
    }
    validate(manifest)
    file = Path(path).resolve() / "manifest.json"
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        with file.open("x", encoding="utf-8") as out:
            json.dump(manifest, out, ensure_ascii=False, indent=2)
            out.write("\n")
    except FileExistsError as e:
        raise B3DError("REVISION_CONFLICT", "清單已存在，未覆寫。", {"file": str(file)}) from e
    except OSError as e:
        raise B3DError("INVALID_ARGUMENT", "無法建立工具目錄或清單。") from e
    return {"file": str(file), "id": name, "version": manifest["version"]}


def _file_action(root, op, manifest, base_revision):
    from . import tool_runtime, tool_registry

    tool_runtime.validate(manifest)
    if op == "tool.register":
        return tool_registry.register(root, manifest, base_revision=base_revision)
    result = {"id": manifest["id"], "version": manifest["version"], "digest": _digest(manifest)}
    if op == "tool.build":
        result["manifest"] = manifest
    if op == "tool.test":
        result["tests"] = []
        for example in manifest["examples"]:
            mesh = tool_runtime.evaluate(manifest, example)
            if mesh != tool_runtime.evaluate(manifest, example):
                raise B3DError("EXECUTION_FAILED", "相同輸入的幾何結果不一致。")
            result["tests"].append({"input": example, "mesh_digest": _digest(mesh), "area": mesh["area"]})
    return result


def _runs(db):
    db.execute("CREATE TABLE IF NOT EXISTS tool_runs(run_id TEXT PRIMARY KEY, payload TEXT NOT NULL)")


def _history(root, run_id=None):
    with closing(store.connect(root)) as db:
        _runs(db)
        if run_id is None:
            return {"items": [{"run_id": row[0], **json.loads(row[1])}
                              for row in db.execute("SELECT * FROM tool_runs ORDER BY rowid DESC")]}
        row = db.execute("SELECT payload FROM tool_runs WHERE run_id=?", (run_id,)).fetchone()
        if not row:
            raise B3DError("NOT_FOUND", "無此工具重播紀錄。")
        return json.loads(row[0])


def _publish(root, request, meshes, provenance):
    from . import studio

    steps = [{"operation": "mesh.data", "parameters": {
        key: mesh[key] for key in ("name", "vertices", "faces")
    }} for mesh in meshes]
    return studio.apply(root, request["parameters"]["scene"], steps,
                        base_revision=request.get("base_revision"),
                        provenance={"operation": request["operation"], **provenance})


def _run(root, request, target):
    from . import tool_registry, tool_runtime

    p = request["parameters"]
    if request["operation"] == "tool.replay":
        saved = _history(root, target)
        package = tool_registry.pinned(root, saved["spec"], saved["digest"],
                                       lock_digest=saved["lock_digest"])
        inputs = saved["input"]
        name = p.get("name", saved["name"])
    else:
        saved = None
        package = tool_registry.resolve(root, target)
        inputs = p.get("input", {})
        name = p.get("name", package["manifest"]["id"])
    mesh = tool_runtime.evaluate(package["manifest"], inputs)
    record = {
        "spec": package["manifest"]["id"] + "@" + package["manifest"]["version"],
        "digest": package["digest"], "lock_digest": package["lock"]["digest"],
        "name": name, "input": inputs, "input_digest": _digest(inputs),
        "mesh_digest": _digest(mesh),
    }
    if saved is not None and any(saved[k] != record[k] for k in ("input_digest", "mesh_digest")):
        raise B3DError("REVISION_CONFLICT", "重播結果與已保存的輸入或網格摘要不同。")
    # 計算成功即有重播資料。發布失敗也能從 history 找到並重用網格。
    run_id = "run_" + uuid4().hex
    with closing(store.connect(root)) as db, store.transaction(db):
        _runs(db)
        db.execute("INSERT INTO tool_runs VALUES (?,?)", (run_id, store._encode(record)))
    result = {**record, "run_id": run_id, "mesh": mesh, "lock": package["lock"]}
    if "scene" in p:
        result["publication"] = _publish(root, request, [{"name": name, **mesh}],
                                         {**record, "run_id": run_id, "lock": package["lock"]})
        result["revision"] = result["publication"]["revision"]
    return result


def dispatch(root: Path, request: dict) -> dict:
    op, p = request["operation"], request["parameters"]
    if op.startswith("workflow."):
        from . import workflow
        definition = _read(p["file"])
        if op == "workflow.inspect":
            return {"definition": definition}
        plan = workflow.plan(root, definition, p.get("input", {}))
        if op == "workflow.plan":
            return plan
        if op != "workflow.run":
            raise B3DError("NOT_FOUND", "無此工作流操作。")
        result = workflow.run(root, plan)
        result["definition_digest"] = _digest(definition)
        result["locks"] = {step: package["lock"] for step, package in plan["packages"].items()}
        if "scene" in p:
            result["publication"] = _publish(root, request, result["meshes"], {
                "id": plan["id"], "locks": result["locks"], "definition": definition,
                "definition_digest": result["definition_digest"], "input": plan["inputs"],
                "input_digest": _digest(plan["inputs"]), "mesh_digest": _digest(result["meshes"])})
            result["revision"] = result["publication"]["revision"]
        return result
    if op in {"tool.register", "tool.validate", "tool.test", "tool.build"}:
        return _file_action(root, op, _read(p["file"]), request.get("base_revision"))
    if op == "tool.history":
        return _history(root)
    if op == "tool.search":
        from . import tool_registry
        return tool_registry.search(root, p.get("query", ""))
    target, = request["targets"]
    if op == "tool.create":
        return _create(target, p["path"])
    if op in {"tool.run", "tool.replay"}:
        return _run(root, request, target)
    from . import tool_registry
    if op == "tool.inspect":
        return tool_registry.resolve(root, target, active=False)
    if op in {"tool.upgrade", "tool.install", "tool.rollback"}:
        if op == "tool.rollback":
            target = target.partition("@")[0] + "@" + p["to"]
        return tool_registry.install(root, target, plan=p.get("plan", False),
                                     base_revision=request.get("base_revision"))
    raise B3DError("NOT_FOUND", "無此工具操作。")
