"""M8 原生交換。每次工作都鎖定建置，只在隔離檔完成重開驗證後公布新版本。"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import tempfile

from . import B3DError, engine, forge_channel, migration_blender


_WORKER = Path(__file__).with_name("m8_blend_worker.py").resolve()


def resolve(params):
    build = params.get("build_id")
    exe = params.get("blender")
    if exe and (not isinstance(exe, str) or not Path(exe).is_absolute()):
        raise B3DError("INVALID_ARGUMENT", "blender 必須是執行檔絕對路徑。")
    if exe:
        info = engine.probe_path(exe)
        if build and build != info.get("build_id") and params.get("workspace"):
            info = forge_channel.resolve(Path(params["workspace"]), build)
            if Path(info["path"]).resolve() != Path(exe).resolve():
                raise B3DError("REVISION_CONFLICT", "執行檔與建置鎖不符。")
    elif params.get("workspace") and Path(params["workspace"], ".b3d", "workspace.sqlite3").is_file():
        info = forge_channel.resolve(Path(params["workspace"]), build or "stable")
    else:
        info = engine._require({"build_id": build})
    if not info.get("available"):
        raise B3DError("MISSING_DEPENDENCY", "找不到指定的 Blender。", info)
    if build and info["build_id"] != build:
        raise B3DError("REVISION_CONFLICT", "來源建置與指定的 Blender 不符。",
                       {"expected": build, "actual": info["build_id"]})
    engine.verify(info)
    return info


def _run(info, params, **job):
    engine.verify(info)
    with tempfile.TemporaryDirectory() as directory:
        src, dst = Path(directory, "request.json"), Path(directory, "result.json")
        src.write_text(json.dumps(dict(job, params=params), allow_nan=False, default=str), "utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "BLENDER_"))}
        for key in ("BLENDER_USER_RESOURCES", "TEMP", "TMP", "TMPDIR", "USERPROFILE",
                    "APPDATA", "LOCALAPPDATA", "HOME"):
            env[key] = directory
        cmd = [info["path"], "--background", "--factory-startup", "--disable-autoexec",
               "--threads", str(engine._threads()), "--python-exit-code", "1",
               *engine.bootstrap(info), "--python", _WORKER, "--", src, dst]
        try:
            proc = subprocess.run(cmd, cwd=directory, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  timeout=300, creationflags=engine._FLAGS)
        except subprocess.TimeoutExpired as exc:
            raise B3DError("WAIT_TIMEOUT", "Blender 擷取逾時。") from exc
        if proc.returncode or not dst.is_file():
            raise B3DError("EXECUTION_FAILED", "Blender 交換程序中止。",
                           {"log": proc.stdout[-2048:].decode("utf-8", "replace")})
        result = json.loads(dst.read_text("utf-8"))
        if "error" in result:
            raise B3DError(**result["error"])
        result["metadata"].update(build_id=info["build_id"], worker_sha256=engine._digest(_WORKER))
        return result


def _source(path, params):
    path = Path(path).resolve()
    if not path.is_file():
        raise B3DError("MISSING_DEPENDENCY", "找不到來源場景。", {"chain": [str(path)]})
    return path, dict(params, dependency_root=str(Path(params.get("dependency_root") or path.parent).resolve()))


def _unchanged(path, digest):
    if engine._digest(path) != digest:
        raise B3DError("REVISION_CONFLICT", "Blender 來源已改變，請重新取得基準。")


def import_asset(path, params):
    path, params = _source(path, params)
    info = resolve(params)
    digest = engine._digest(path)
    if params.get("target_blender") or params.get("target_build_id"):
        target = resolve(dict(params, blender=params.get("target_blender"),
                              build_id=params.get("target_build_id")))
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder, "converted.blend")
            converted = migration_blender.convert(path, info, target, dest,
                                                  allow_bake=params.get("allow_bake") is True)
            result = _run(target, params, source=dest)
            result["metadata"].update(build_id=info["build_id"], target_build_id=target["build_id"],
                                      baked=converted["baked"], output_sha256=converted["output_sha256"])
            for name in converted["baked"]:
                result["losses"].append(dict(object=name, feature="GeometryNodeB3DRoad",
                                             action="baked_static_mesh"))
    elif params.get("packed_output"):
        output = Path(params["packed_output"]).absolute()
        if output.suffix.lower() != ".blend" or output.exists() or output.is_symlink():
            raise B3DError("REVISION_CONFLICT", "打包副本需指定新 .blend 檔。")
        output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
            staged = Path(tmp, "packed.blend")
            result = _run(info, params, source=path, output=staged, if_deps=True)
            if staged.exists() or result["dependencies"]:
                engine._check_output(staged)
                reopened = _run(info, dict(params, previous=None, pairing={}), source=staged)
                if reopened["dependencies"]:
                    raise B3DError("MISSING_DEPENDENCY", "打包後仍有外部依賴。",
                                   {"dependencies": reopened["dependencies"]})
                _check_reopen(result, reopened)
                _unchanged(path, digest)
                result["metadata"]["packed_sha256"] = engine._digest(staged)
                _place(staged, output)
    else:
        result = _run(info, params, source=path)
    _unchanged(path, digest)
    result["metadata"]["source_sha256"] = digest
    return result


def _matches(a, b):
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_matches(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return all(k in b and _matches(v, b[k]) for k, v in a.items())
    if type(a) in (int, float) and type(b) in (int, float):
        return math.isclose(a, b, abs_tol=1e-5, rel_tol=1e-6)
    return a == b


def _check_changes(result, changes):
    for change in changes:
        key, field, expected = (change[k] for k in ("entity_id", "field", "value"))
        node = result["nodes"].get(key)
        if field in ("delete", "deleted"):
            actual = node is None
        elif not node:
            actual = None
        elif field == "position":
            actual = node["matrix"][3:12:4]
        elif field == "base_color":
            actual = result["materials"][node["materials"][change.get("slot", 0)]]["base_color"]
        else:
            actual = node.get(field)
        if not _matches(expected, actual):
            raise B3DError("REVISION_CONFLICT", "重開後的值與提交提案不同。",
                           dict(entity_id=key, field=field, expected=expected, actual=actual))


def _place(staged, path):
    try:
        (os.rename if os.name == "nt" else os.link)(staged, path)
    except FileExistsError as exc:
        raise B3DError("REVISION_CONFLICT", "目的檔已建立。") from exc


def _check_reopen(candidate, result):
    for section in ("nodes", "meshes", "materials", "textures"):
        if not _matches(candidate[section], result[section]) or candidate[section].keys() != result[section].keys():
            raise B3DError("REVISION_CONFLICT", "重開後的候選內容不一致。", {"section": section})


def _publish(path, params, *, source=None, changes=None, asset=None):
    path = Path(path).absolute()
    if path.suffix.lower() != ".blend":
        raise B3DError("INVALID_ARGUMENT", "請指定 .blend 目的檔。")
    if path.exists() or path.is_symlink():
        raise B3DError("REVISION_CONFLICT", "目的檔已存在。")
    info = resolve(params)
    if source:
        digest = engine._digest(source)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp, "candidate.blend")
        candidate = _run(info, params, source=source, asset=asset, changes=changes, output=staged)
        engine._check_output(staged)
        result = _run(info, params, source=staged)
        _check_reopen(candidate, result)
        if source:
            _check_changes(result, changes)
            _unchanged(source, digest)
        else:
            for key, node in asset["nodes"].items():
                reopened = result["nodes"].get(key, {})
                for field in ("parent", "matrix", "visible", "materials", "components"):
                    if field in node and not _matches(node[field], reopened.get(field)):
                        raise B3DError("INCOMPATIBLE_ENGINE", "原生場景無法表示匯出值。",
                                       dict(entity_id=key, field=field))
        result["metadata"]["source_sha256"] = engine._digest(staged)
        _place(staged, path)
    return result


def apply_edits(path, destination, changes, params):
    source, params = _source(path, params)
    return _publish(destination, dict(params, previous=None, pairing={}), source=source, changes=changes)


def export_asset(asset, path, params):
    losses = []
    for key, node in asset["nodes"].items():
        source = node.get("source", {})
        if source.get("geometry_nodes"):
            if not source.get("can_bake") or params.get("allow_bake") is not True:
                raise B3DError("INCOMPATIBLE_ENGINE", "節點圖未授權烘焙或缺少可驗證的轉換路線。",
                               {"entity_id": key, "nodes": source["geometry_nodes"],
                                "can_bake": bool(source.get("can_bake"))})
        if source.get("modifiers"):
            losses.append(dict(entity_id=key, action="evaluated_mesh", modifiers=source["modifiers"]))
    result = _publish(path, params, asset=asset)
    return dict(output=str(path), output_sha256=result["metadata"]["source_sha256"],
                metadata=result["metadata"], losses=losses + result["losses"], nodes=len(result["nodes"]))
