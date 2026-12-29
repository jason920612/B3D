"""候選建置驗收與固定版本的場景比較。"""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
from uuid import uuid4

from . import B3DError, engine, store, studio


_PROBE = Path(__file__).resolve().with_name("forge_test_blender.py")
_NODE_PROBE = _PROBE.parents[1] / "examples" / "engine" / "core" / "probe.py"


def _scene(root, name):
    """受理時記住確切的不可變原件，排隊期間不跟隨場景頭。"""
    if not isinstance(name, str) or not name.strip():
        raise B3DError("INVALID_ARGUMENT", "請指定已發布場景 ID。")
    name = name.removeprefix("/scenes/")
    origin = None
    if not name.endswith("_main"):
        try:
            origin = studio.inspect(root, name)
        except B3DError as exc:
            if exc.code != "NOT_FOUND":
                raise
    if origin is None:
        with closing(store.connect(root)) as db:
            origin = store.world(db, name.removesuffix("_main"))
        if origin is None:
            raise B3DError("NOT_FOUND", "沒有對應的原生場景或城市。", {"scene": name})
    source = Path(origin["artifacts"]["blend"]).resolve()
    if not source.is_relative_to(root / ".b3d") or not source.is_file():
        raise B3DError("MISSING_DEPENDENCY", "場景原件必須在工作空間中。")
    return {"scene_id": origin["scene_id"], "revision": origin["revision"],
            "source": str(source.relative_to(root)), "sha256": engine._digest(source)}


def freeze(root, request):
    """由工作佇列受理程式呼叫。名稱在此解析一次，後續只接收建置識別。"""
    from . import forge_channel
    root = Path(root).resolve()
    p = request["parameters"].copy()
    op = request["operation"]
    if op == "engine.test":
        refs = [p.get("build_id")]
        if p.get("suite", "smoke") not in ("smoke", "city-node"):
            raise B3DError("INVALID_ARGUMENT", "suite 必須是 smoke 或 city-node。")
    elif op == "engine.compare":
        values = p.get("engines", "")
        refs = [s.strip() for s in values.split(",")] if isinstance(values, str) else values
        if not isinstance(refs, list) or len(refs) < 2:
            raise B3DError("INVALID_ARGUMENT", "至少需要兩個引擎，請以逗號分隔。")
    else:
        raise B3DError("INVALID_ARGUMENT", "未知引擎驗證操作。")
    if not all(isinstance(v, str) and v.strip() for v in refs):
        raise B3DError("INVALID_ARGUMENT", "引擎識別不可空白。")
    engines = [forge_channel.resolve(root, v) for v in refs]
    if any(not item.get("available") or not item.get("build_id") for item in engines):
        raise B3DError("CAPABILITY_UNAVAILABLE", "至少一個引擎無法啟動。")
    lock = {"build_ids": [item["build_id"] for item in engines],
            "refs": refs, "probe_sha256": engine._digest(_PROBE)}
    if op == "engine.test":
        needs_node = (engines[0].get("profile") == "extension"
                      or engines[0].get("required_suite") == "city-node")
        p["suite"] = "city-node" if needs_node else p.get("suite", "smoke")
        if p["suite"] == "city-node" and engines[0].get("profile") != "extension":
            if not _NODE_PROBE.is_file():
                raise B3DError("MISSING_DEPENDENCY", "缺少核心道路節點驗收腳本。")
            lock["node_probe_sha256"] = engine._digest(_NODE_PROBE)
    elif "scene" in p:
        lock["scene"] = _scene(root, p["scene"])
    return {**request, "parameters": p, "_test_lock": lock}


def _run(info, directory, mode, suite, blend, *, core=False):
    """每一步均使用新的設定及暫存，保留獨立程序日誌。"""
    directory.mkdir()
    output = directory / "probe.json"
    log = directory / "blender.log"
    args = [info["path"], "--background", "--factory-startup", "--disable-autoexec"]
    if mode != "create" and not core:
        args.append(str(blend))
    args.extend(["--threads", str(engine._threads()), "--python-exit-code", "1",
                 *engine.bootstrap(info), "--python"])
    if core:
        output = blend.parent / (mode + ".json")
        args.extend([str(_NODE_PROBE), "--", mode, str(blend.parent)])
    else:
        args.extend([str(_PROBE), "--", mode, suite, str(output), str(blend)])
    keys = ("PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "SYSTEMDRIVE",
            "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "LANG", "LC_ALL")
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    start = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(dir=directory) as scratch, log.open("xb") as out:
            for key in ("BLENDER_USER_RESOURCES", "TEMP", "TMP", "TMPDIR", "USERPROFILE",
                        "APPDATA", "LOCALAPPDATA", "HOME"):
                env[key] = scratch
            run = subprocess.run(args, cwd=scratch, env=env, creationflags=engine._FLAGS,
                                 stdin=subprocess.DEVNULL, stdout=out,
                                 stderr=subprocess.STDOUT, timeout=300)
        if run.returncode or not output.is_file():
            with log.open("rb") as f:
                f.seek(max(0, log.stat().st_size - 2048))
                detail = f.read().decode("utf-8", "replace").strip()
            raise B3DError("EXECUTION_FAILED", "引擎未完成驗收步驟。",
                           {"step": mode, "returncode": run.returncode,
                            "log": str(log), "diagnostic": detail})
        data = json.loads(output.read_text(encoding="utf-8"))
    except subprocess.TimeoutExpired as exc:
        raise B3DError("WAIT_TIMEOUT", "引擎驗收步驟逾時。", {"log": str(log)}) from exc
    except (OSError, ValueError) as exc:
        raise B3DError("EXECUTION_FAILED", f"無法執行或讀取驗收步驟，{exc}",
                       {"step": mode, "log": str(log)}) from exc
    if not isinstance(data, dict) or data.get("version") != info["version"]:
        raise B3DError("EXECUTION_FAILED", "驗收版本不符。", {"log": str(log)})
    if core:
        if (not data.get("ok") or data.get("node") != "GeometryNodeB3DRoad"
                or data.get("action") != mode or not data.get("available")
                or data.get("mesh", {}).get("area") != 252.0
                or data.get("updated_mesh", {}).get("faces") != 4):
            raise B3DError("EXECUTION_FAILED", "原生道路節點結果不符。", {"log": str(log)})
    elif data.get("protocol") != "1.0" or not data.get("metrics", {}).get("geometry_digest"):
        raise B3DError("EXECUTION_FAILED", "驗收協議、版本或場景摘要不符。",
                       {"step": mode, "log": str(log)})
    return {**data, "elapsed_ms": round((time.monotonic() - start) * 1000, 2),
            "log": str(log)}


def _test(info, directory, suite):
    core = suite == "city-node" and info.get("profile") != "extension"
    if core:
        suite = "smoke"
    blend = directory / "check.blend"
    first = _run(info, directory / "create", "create", suite, blend)
    engine._check_output(blend)
    checksum = engine._digest(blend)
    reopened = _run(info, directory / "reopen", "reopen", suite, blend)
    if (engine._digest(blend) != checksum or not reopened.get("cube") or
            any(first[k] != reopened[k] for k in ("cube", "road", "metrics", "capabilities"))):
        raise B3DError("EXECUTION_FAILED", "重開後形狀、能力或原件內容不一致。")
    if suite == "city-node" and (not reopened.get("road") or not reopened["capabilities"]["road"]):
        raise B3DError("CAPABILITY_UNAVAILABLE", "建置不具備道路生成操作。")
    # 使用產品正式橋接再次開啟，防止只有獨立探測腳本可執行。
    bridge = studio.run_blender("Validation", [], directory, blend=blend,
                                readonly=True, info=info)
    if (not any(o["id"] == "b3d-validation-cube" and o["dimensions"] == [2, 2, 2]
                for o in bridge["objects"]) or engine._digest(blend) != checksum):
        raise B3DError("EXECUTION_FAILED", "一般場景橋接未能讀回原有物件。")
    checks = {"create": first, "reopen": reopened,
              "studio": {"passed": True, "objects": len(bridge["objects"])}}
    result = {"blend": str(blend), "sha256": checksum, "cube": reopened["cube"],
              "road": reopened["road"], "capabilities": reopened["capabilities"],
              "metrics": reopened["metrics"], "checks": checks}
    if core:
        road = directory / "core" / "road.blend"
        checks["node_create"] = _run(info, directory / "core_create", "create", suite, road, core=True)
        engine._check_output(road)
        digest = engine._digest(road)
        checks["node_reopen"] = _run(info, directory / "core_reopen", "reopen", suite, road, core=True)
        if (engine._digest(road) != digest or
                checks["node_create"]["mesh"] != checks["node_reopen"]["mesh"]):
            raise B3DError("EXECUTION_FAILED", "核心節點重新載入結果不符。")
        result.update(cube_blend=str(blend), blend=str(road), sha256=digest,
                      road=checks["node_reopen"]["mesh"])
    return result


def _compare(root, lock, infos, directory):
    source = directory / "shared.blend"
    scene = lock.get("scene")
    if scene:
        path = (root / scene["source"]).resolve()
        if not path.is_relative_to(root / ".b3d") or not path.is_file():
            raise B3DError("MISSING_DEPENDENCY", "同場景比較的原件已遺失。")
        shutil.copyfile(path, source)
    else:
        _run(infos[0], directory / "fixture", "create", "smoke", source)
        scene = {"scene_id": "validation-cube", "revision": None, "sha256": engine._digest(source)}
    rows = []
    for i, info in enumerate(infos):
        if engine._digest(source) != scene["sha256"]:
            raise B3DError("REVISION_CONFLICT", "比較用的快照已改動。")
        result = _run(info, directory / str(i), "measure", "smoke", source)
        rows.append({"build_id": info["build_id"], "engine": lock["refs"][i],
                     "version": result["version"], "capabilities": result["capabilities"],
                     "metrics": result["metrics"], "elapsed_ms": result["elapsed_ms"],
                     "log": result["log"]})
    if engine._digest(source) != scene["sha256"]:
        raise B3DError("REVISION_CONFLICT", "比較過程中快照遭改動。")
    differences = []
    for i, row in enumerate(rows[1:], 1):
        for section in ("metrics", "capabilities"):
            for key in sorted(set(row[section]) | set(rows[0][section])):
                a, b = rows[0][section].get(key), row[section].get(key)
                if a != b:
                    differences.append({"index": i, "group": section, "key": key,
                                        "baseline": a, "candidate": b})
    return {"equivalent": not any(x["group"] == "metrics" for x in differences),
            "scene": scene, "blend": str(source), "sha256": scene["sha256"],
            "engines": rows, "differences": differences}


def dispatch(root: Path, request: dict) -> dict:
    from . import forge_channel
    root = Path(root).resolve()
    if "_test_lock" not in request:
        request = freeze(root, request)
    lock = request["_test_lock"]
    testing = request["operation"] == "engine.test"
    infos = [forge_channel.resolve(root, key) for key in lock["build_ids"]]
    if (engine._digest(_PROBE) != lock["probe_sha256"] or
            ("node_probe_sha256" in lock and (not _NODE_PROBE.is_file() or
                engine._digest(_NODE_PROBE) != lock["node_probe_sha256"]))):
        raise B3DError("REVISION_CONFLICT", "驗收腳本已更新，請重新提交。")
    directory = root / ".b3d" / "forge" / "validation" / uuid4().hex
    directory.mkdir(parents=True)
    report = {"report": str(directory / "report.json"), "operation": request["operation"],
              "at": datetime.now(timezone.utc).isoformat(), **lock}
    if testing:
        report.update(build_id=infos[0]["build_id"], suite=request["parameters"]["suite"],
                      profile=infos[0].get("profile"), version=infos[0]["version"])
    failure = None
    try:
        if testing:
            report.update(_test(infos[0], directory, report["suite"]), passed=True)
        else:
            report.update(_compare(root, lock, infos, directory))
        for key in lock["build_ids"]:
            forge_channel.resolve(root, key)
    except (OSError, B3DError) as exc:
        failure = exc if isinstance(exc, B3DError) else B3DError("EXECUTION_FAILED", str(exc))
        report.update(passed=False, error={"code": failure.code, "message": str(failure),
                                           "details": dict(failure.details)})
    Path(report["report"]).write_text(json.dumps(report, indent=2, ensure_ascii=False,
                                                allow_nan=False), encoding="utf-8")
    if request.get("task_id"):
        from .forge_jobs import before_publish
        before_publish(root, request)
    if testing:
        entry = forge_channel.record_test(root, report["build_id"], report)
        report["test_id"] = entry["test_id"]
    if failure:
        failure.details.update(report=report["report"])
        raise failure
    return report
