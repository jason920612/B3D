"""版本化一般場景。背景程序只寫新目錄，最後以短交易發布整份場景。"""
from __future__ import annotations

from contextlib import closing
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from uuid import uuid4

from . import B3DError, engine, store

_SCRIPT = Path(__file__).resolve().with_name("studio_blender.py")


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS studio_versions(
        scene_id TEXT NOT NULL, revision TEXT PRIMARY KEY REFERENCES revisions,
        directory TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, sha256 TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS studio_names ON studio_versions(scene_id)")


def _name(name):
    if isinstance(name, str):
        name = name.removeprefix("/scenes/")
    if (not isinstance(name, str) or not re.fullmatch(r"[\w][\w .-]*", name)
            or name != name.strip() or len(name.encode("utf-8")) > 63 or name.endswith("_main")):
        raise B3DError("INVALID_ARGUMENT", "場景名稱限 63 UTF-8 位元組，使用字母、數字、空格、點、底線或連字號，保留 _main 結尾給城市場景。")
    return name


def _validate(steps):
    if not isinstance(steps, list):
        raise B3DError("INVALID_ARGUMENT", "steps 必須是陣列。")
    from .native import validate_step
    for i, step in enumerate(steps):
        if not (isinstance(step, dict) and set(step) <= {"operation", "parameters", "targets"}
                and isinstance(step.get("operation"), str) and step["operation"]
                and isinstance(step.get("parameters"), dict)
                and isinstance(step.get("targets", []), list)
                and all(isinstance(t, str) and t.strip() for t in step.get("targets", []))):
            raise B3DError("INVALID_ARGUMENT", "步驟需要 operation、parameters 與選用的 targets。", {"step_index": i})
        try:
            validate_step(step)
        except B3DError as exc:
            exc.details.update(step_index=i, operation=step["operation"])
            raise


def run_blender(scene_id, steps, directory, *, blend=None, readonly=False, info=None):
    """受信任的內部介面。呼叫端提供新目錄及已驗證的場景輸入。"""
    _validate(steps)
    directory = Path(directory).resolve()
    info = info or engine._require()
    config = dict(scene_id=scene_id, steps=steps, directory=str(directory),
                  create=blend is None, readonly=readonly)
    try:
        encoded = json.dumps(config, ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise B3DError("INVALID_ARGUMENT", "步驟必須是有限數值與標準 JSON。") from exc
    try:
        with tempfile.TemporaryDirectory(dir=directory) as temp:
            scratch = Path(temp)
            request = scratch / "steps.json"
            response = scratch / "result.json"
            request.write_text(encoded, encoding="utf-8")
            args = [info["path"], "--background", "--factory-startup", "--disable-autoexec",
                    "--threads", str(engine._threads()), "--python-exit-code", "1",
                    *engine.bootstrap(info)]
            if blend is not None:
                args.append(Path(blend).resolve())
            args.extend(["--python", _SCRIPT, "--", request, response])
            env = {k: v for k, v in os.environ.items() if not k.startswith(("BLENDER_", "PYTHON"))}
            env.update(BLENDER_USER_RESOURCES=temp, TEMP=temp, TMP=temp, TMPDIR=temp)
            with tempfile.TemporaryFile() as log:
                engine.verify(info)
                child = subprocess.run(args, cwd=scratch, env=env, creationflags=engine._FLAGS,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                       timeout=3600)
                if child.returncode or not response.is_file():
                    log.seek(max(0, log.tell() - 4096))
                    raise B3DError("EXECUTION_FAILED", "Blender 未完成場景操作。",
                                   {"returncode": child.returncode,
                                    "diagnostic": log.read().decode("utf-8", "replace")})
            output = json.loads(response.read_text(encoding="utf-8"))
            if "error" in output:
                error = output["error"]
                raise B3DError(error["code"], error["message"], error["details"], error["retryable"])
            if not readonly:
                engine._check_output(directory / "scene.blend")
            if info.get("build_id"):
                engine.verify(info)
            return output
    except subprocess.TimeoutExpired as exc:
        raise B3DError("WAIT_TIMEOUT", "Blender 場景工作超過一小時。", retryable=True) from exc
    except (OSError, ValueError) as exc:
        raise B3DError("EXECUTION_FAILED", f"無法處理場景結果，{exc}") from exc


def _current(db, name, revision=None):
    if revision is None:
        return db.execute("SELECT * FROM studio_versions WHERE scene_id=? ORDER BY rowid DESC LIMIT 1",
                          (name,)).fetchone()
    return db.execute("SELECT * FROM studio_versions WHERE scene_id=? AND revision=?",
                      (name, revision)).fetchone()


def _blend(root, row):
    directory = row["directory"]
    if not re.fullmatch(r"\.b3d/studio/[0-9a-f]{32}", directory):
        raise B3DError("INVALID_ARGUMENT", "場景目錄格式不符。")
    path = root / directory / "scene.blend"
    if path.resolve() != path or not path.is_file() or engine._digest(path) != row["sha256"]:
        raise B3DError("MISSING_DEPENDENCY", "此版原生檔缺少或內容已改動，請還原完整版本。",
                       {"scene_id": row["scene_id"], "revision": row["revision"]})
    return path


def _paths(data, before, after):
    if isinstance(data, str) and data.startswith(before):
        return after + data[len(before):]
    if isinstance(data, dict):
        return {k: _paths(v, before, after) for k, v in data.items()}
    if isinstance(data, list):
        return [_paths(x, before, after) for x in data]
    return data


def _describe(root, row):
    blend = _blend(root, row)
    data = json.loads(row["payload"])
    data["results"] = _paths(data["results"], "studio://", str(blend.parent) + os.sep)
    return dict(data, revision=row["revision"], scene_revision=row["revision"],
                artifacts={"blend": str(blend)}, sha256=row["sha256"])


def inspect(root, scene_id, revision=None):
    root = Path(root).resolve()
    name = _name(scene_id)
    with closing(store.connect(root)) as db:
        ensure(db)
        row = _current(db, name, revision)
    if not row:
        raise B3DError("NOT_FOUND", "找不到指定場景或版本。", {"scene_id": name, "revision": revision})
    return _describe(root, row)


def list_scenes(root):
    root = Path(root).resolve()
    with closing(store.connect(root)) as db:
        ensure(db)
        db.execute("BEGIN")
        revision = store.head(db)
        rows = db.execute("""SELECT scene_id,revision,directory,sha256,
            json_array_length(payload, '$.objects') AS object_count FROM studio_versions
            WHERE rowid IN (SELECT MAX(rowid) FROM studio_versions GROUP BY scene_id)
            ORDER BY scene_id""")
        return {"revision": revision, "items": [
            dict(scene_id=r["scene_id"], scene_revision=r["revision"], revision=r["revision"],
                 object_count=r["object_count"], sha256=r["sha256"],
                 artifacts={"blend": str(root / r["directory"] / "scene.blend")})
            for r in rows]}


def _change(root, name, steps, base_revision, creating, provenance):
    root = Path(root).resolve()
    name = _name(name)
    _validate(steps)
    if provenance is not None:
        if not isinstance(provenance, dict):
            raise B3DError("INVALID_ARGUMENT", "來源資訊必須是 JSON 物件。")
        try:
            provenance = json.loads(store._encode(provenance))
        except (ValueError, TypeError) as exc:
            raise B3DError("INVALID_ARGUMENT", "來源資訊必須是有效 JSON。") from exc
    if not creating and not steps:
        raise B3DError("INVALID_ARGUMENT", "scene.run 至少需要一個步驟。")
    with closing(store.connect(root)) as db:
        ensure(db)
        db.execute("BEGIN")
        previous = _current(db, name)
        base = previous["revision"] if previous else None
        if creating and previous:
            raise B3DError("REVISION_CONFLICT", "場景已存在，請改用 scene.run。", {"scene_id": name})
        if not creating and not previous:
            raise B3DError("NOT_FOUND", "請先使用 scene.create 建立場景。", {"scene_id": name})
        if base_revision is not None and base_revision not in (base, store.head(db)):
            raise B3DError("REVISION_CONFLICT", "場景基準版本不符。",
                           {"expected": base_revision, "actual": base, "scene_id": name})
    blend = _blend(root, previous) if previous else None
    # 新場景採目前通道，既有場景的查詢、匯出和後續編輯沿用原始建置。
    expected = None
    if previous:
        source = json.loads(previous["payload"]).get("source")
        expected = source.get("engine") if isinstance(source, dict) else None
        if not isinstance(expected, dict) or not isinstance(expected.get("build_id"), str) or not expected["build_id"]:
            raise B3DError("MISSING_DEPENDENCY", "場景缺少已鎖定的引擎版本，請還原完整資料。",
                           {"scene_id": name, "revision": base})
    with engine.workspace(root):
        info = engine._require(expected)
    readonly = False
    if not creating:
        from .native import READ_ONLY
        readonly = all(step["operation"] in READ_ONLY for step in steps)
    directory = root / ".b3d" / "studio" / uuid4().hex
    directory.mkdir(parents=True)
    output = run_blender(name, steps, directory, blend=blend, readonly=readonly, info=info)
    source = {"scene_id": name, "parent_revision": base, "steps": steps,
              "engine": {k: info[k] for k in ("engine_id", "version", "build_id", "mode")}}
    if provenance is not None:
        source["provenance"] = provenance
    output["source"] = source
    if readonly:
        return dict(output, revision=base, scene_revision=base, sha256=previous["sha256"],
                    artifacts={"blend": str(blend)})
    digest = engine._digest(directory / "scene.blend")
    portable = dict(output, results=_paths(output["results"], str(directory) + os.sep, "studio://"))
    payload = store._encode(portable)
    with closing(store.connect(root)) as db, store.transaction(db):
        current = _current(db, name)
        actual = current["revision"] if current else None
        if base != actual:
            raise B3DError("REVISION_CONFLICT", "其他操作者已修改場景，保留未發布的候選檔案。",
                           {"scene_id": name, "expected": base, "actual": actual,
                            "candidate": str(directory / "scene.blend")})
        revision = store.advance(db, actor="studio", operation="scene.create" if creating else "scene.run",
                                 details={"scene_id": name, "source_revision": base, "sha256": digest})
        db.execute("INSERT INTO studio_versions VALUES (?,?,?,?,?)",
                   (name, revision, directory.relative_to(root).as_posix(), payload, digest))
    return dict(output, revision=revision, scene_revision=revision, sha256=digest,
                artifacts={"blend": str(directory / "scene.blend")})


def create(root, scene_id, *, steps=None, base_revision=None, provenance=None):
    return _change(root, scene_id, [] if steps is None else steps, base_revision, True, provenance)


def apply(root, scene_id, steps, *, base_revision=None, provenance=None):
    return _change(root, scene_id, steps, base_revision, False, provenance)


def _steps(params):
    if "file" not in params:
        return params.get("steps", [])
    if "steps" in params:
        raise B3DError("INVALID_ARGUMENT", "請擇一提供 steps 或 file。")
    from .cli import decode
    try:
        data = decode(Path(params["file"]).read_text(encoding="utf-8-sig"))
    except (ValueError, OSError) as exc:
        raise B3DError("INVALID_ARGUMENT", f"無法讀取場景步驟，{exc}") from exc
    if isinstance(data, dict) and set(data) == {"steps"}:
        return data["steps"]
    _validate(data)
    return data


def dispatch(root, request):
    op = request["operation"]
    p = request.get("parameters", {})
    targets = request.get("targets", [])
    base = request.get("base_revision")
    if op == "scene.list":
        return list_scenes(root)
    if op == "scene.create":
        return create(root, p.get("name"), steps=_steps(p), base_revision=base)
    if len(targets) != 1:
        raise B3DError("INVALID_ARGUMENT", "請指定一個一般場景。")
    if op == "scene.inspect":
        return inspect(root, targets[0], p.get("revision"))
    if op == "scene.run":
        return apply(root, targets[0], _steps(p), base_revision=base)
    raise B3DError("INVALID_ARGUMENT", "不支援此場景操作。")
