"""M11 在隔離副本求值，完成全部通道後才交付一份不可變候選。"""
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time

from . import B3DError, engine, game, m8_blend, m8_store
from .game_commands_m11_bake import validate

WORKER = Path(__file__).with_name("m11_bake_worker.py").resolve()


def _source(root, folder, src, params):
    options = {k: params[k] for k in ("build_id", "blender") if k in params}
    options["workspace"] = str(root)
    if "asset_id" in src:
        entry = m8_store.read(folder, src["asset_id"], src["revision"])
        if entry["params"].get("format") != "blend":
            raise B3DError("INVALID_ARGUMENT", "請選擇 M8 的 blend 來源版本。")
        digest = m8_store.checked(entry["source_digest"])
        path = folder / "originals" / (digest + ".blend")
        deps = path.parent
        pinned = entry["params"].get("build_id")
        if pinned:
            if options.get("build_id", pinned) != pinned:
                raise B3DError("REVISION_CONFLICT", "指定版本與來源建置不符。")
            options["build_id"] = pinned
    else:
        path = (root / src["path"]).resolve()
        deps = (root / src["dependency_root"]).resolve() if "dependency_root" in src else path.parent
        digest = m8_store.checked(src["source_digest"])
    if path.suffix.lower() != ".blend" or not path.is_file() or not deps.is_dir():
        raise B3DError("MISSING_DEPENDENCY", "找不到指定 .blend 來源或依賴根目錄。")
    m8_blend._unchanged(path, digest)
    return path, digest, deps, m8_blend.resolve(options)


def _worker(info, job, directory, check):
    engine.verify(info)
    directory.mkdir()
    src, dst = directory/"job.json", directory/"result.json"
    src.write_bytes(m8_store.encode(job))
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "BLENDER_"))}
    for k in ("BLENDER_USER_RESOURCES", "TEMP", "TMP", "TMPDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME"):
        env[k] = str(directory)
    cmd = [info["path"], "--background", "--factory-startup", "--disable-autoexec", "--threads",
           str(engine._threads()), "--python-exit-code", "1", *engine.bootstrap(info),
           "--python", str(WORKER), "--", str(src), str(dst)]
    deadline = time.monotonic() + 600
    check()
    with (directory / "blender.log").open("w+b") as log, subprocess.Popen(
            cmd, cwd=directory, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
            creationflags=engine._FLAGS) as process:
        try:
            while process.poll() is None:
                check()
                if time.monotonic() > deadline:
                    raise B3DError("WAIT_TIMEOUT", "Blender 材質烘焙逾時。")
                try:
                    process.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        if process.returncode or not dst.is_file():
            log.seek(max(0, log.tell()-2048))
            raise B3DError("EXECUTION_FAILED", "Blender 材質求值失敗。",
                           {"log": log.read().decode("utf-8", "replace")})
    check()
    reply = json.loads(dst.read_bytes())
    if "error" in reply:
        raise B3DError(**reply["error"])
    return reply


def _verify(sources):
    for path, digest, deps, records in sources:
        m8_blend._unchanged(path, digest)
        for item in records:
            actual = (deps / item["path"]).resolve()
            if not actual.is_relative_to(deps) or not actual.is_file() or engine._digest(actual) != item["sha256"]:
                raise B3DError("REVISION_CONFLICT", "外部貼圖或相依檔案已變動。", {"path": item["path"]})


def execute(root, request):
    validate(request)
    p = request["parameters"]
    destination = game.data_root(root, request.get("branch", "main"))
    task = request["request_id"]

    def check():
        if re.fullmatch("game_[0-9a-f]{32}", task) and (destination / (task + ".cancel")).exists():
            raise B3DError("CANCELLED", "已取消材質烘焙，未發布候選。")

    materials, reports, sources = {}, [], []
    with TemporaryDirectory(prefix="b3d-m11-") as tmp:
        stage = Path(tmp).resolve()
        for index, src in enumerate(p["sources"]):
            check()
            path, digest, deps, info = _source(root, destination/"assets", src, p)
            job = dict(source=str(path), source_digest=digest, dependency_root=str(deps), selector=src,
                       width=p["width"], height=p["height"])
            try:
                reply = _worker(info, job, stage / str(index), check)
            except B3DError as exc:
                exc.details.update(index=index, material_id=src["material_id"], frame=src["frame"])
                raise
            report = reply["report"]
            report.update(build_id=info["build_id"], worker_sha256=engine._digest(WORKER),
                          source_digest=digest, material_id=src["material_id"])
            if "revision" in src:
                report.update(asset_id=src["asset_id"], revision=src["revision"])
            sources.append((path, digest, deps, report["dependencies"]))
            reports.append(report)
            materials[src["material_id"]] = dict(reply["graph"], source=report)
        wire = {"protocol": "1.0", "operation": "game.material.compile", "request_id": task,
                "parameters": {"material_ids": list(materials), "profiles": p["profiles"], "materials": materials}}
        if len(json.dumps(wire, allow_nan=False, separators=(",", ":"))) > 60 * 1024 * 1024:
            raise B3DError("RESOURCE_EXHAUSTED", "材質圖超出原生傳輸上限。")
        check()
        # 在臨時根目錄執行正式編譯，避免候選驗證或取消失敗污染分支。
        result = game._send(stage, wire)
        digest = m8_store.checked(result["candidate"])
        rel = Path("lighting", "materials", f"candidate-{digest}.json")
        payload = m8_store.load(stage/rel, digest)
        _verify(sources)
        check()
        m8_store.write(destination/rel, payload)
        return dict(result, bakes=reports)
