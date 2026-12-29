"""獨立於場景發布的模擬輸入、軌跡及檢查點。"""

import hashlib
import json
import math
import platform
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import B3DError, __version__, sim_cache, sim_physics, store


def ensure(db):
    db.execute("CREATE TABLE IF NOT EXISTS sim_runs (run_id TEXT PRIMARY KEY, data TEXT NOT NULL)")


def _id(data):
    return "sim_" + hashlib.sha256(data.encode("utf-8")).hexdigest()


def _load(db, key):
    row = db.execute("SELECT data FROM sim_runs WHERE run_id=?", (key,)).fetchone()
    if not row:
        raise B3DError("NOT_FOUND", "找不到模擬紀錄。", {"run_id": key})
    if _id(row[0]) != key:
        raise B3DError("EXECUTION_FAILED", "模擬輸入或結果已損壞。", {"run_id": key})
    return json.loads(row[0])


def _summary(key, record):
    r = record["result"]
    return {
        "run_id": key, "previous": record["previous"], "created": record["created"],
        "solver_version": r["solver_version"], "workers": r["workers"],
        "digest": r["digest"], "reuse": r["reuse"],
        "checkpoints": {name: [item["frame"] for item in items]
                        for name, items in r["checkpoints"].items()},
    }


def _run(db, params):
    if ("file" in params) == ("config" in params):
        raise B3DError("INVALID_ARGUMENT", "file 與 config 必須指定其中一個。")
    if "file" in params:
        from .core import _read_source
        config = _read_source(params["file"])
    else:
        config = params["config"]
    previous = params.get("previous")
    prior = _load(db, previous)["result"] if "previous" in params else None
    result = sim_cache.run(config, prior, params.get("workers", 1))
    record = {
        "result": result, "previous": previous, "created": datetime.now(timezone.utc).isoformat(),
        "environment": {"b3d": __version__, "python": platform.python_version(),
                        "os": platform.system(), "machine": platform.machine(),
                        "units": {"length": "m", "time": "s", "up": "Z"},
                        "tolerance": sim_physics.TOLERANCE},
    }
    data = json.dumps(record, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    key = _id(data)
    db.execute("INSERT INTO sim_runs(run_id,data) VALUES(?,?)", (key, data))
    return _summary(key, record)


def _inspect(db, params):
    key = params["run_id"]
    record = _load(db, key)
    result = record["result"]
    config = result["config"]
    response = {**_summary(key, record), "config": config, "environment": record["environment"]}
    if "frame" in params:
        frame = params["frame"]
        if type(frame) is not int or not config["start"] <= frame <= config["end"]:
            raise B3DError("INVALID_ARGUMENT", "影格超出模擬區間或格式錯誤。")
        response["samples"] = {name: samples[frame - config["start"]]
                               for name, samples in result["tracks"].items()}
    return response


def _compare(db, params):
    tolerance = params.get("tolerance", sim_physics.TOLERANCE)
    if type(tolerance) not in (int, float) or tolerance < 0 or not math.isfinite(tolerance):
        raise B3DError("INVALID_ARGUMENT", "容差必須是非負有限數值。")
    a, b = [_load(db, params[side])["result"] for side in ("left", "right")]
    if (a["tracks"].keys() != b["tracks"].keys()
            or any(a["config"][k] != b["config"][k] for k in ("fps", "start", "end"))):
        raise B3DError("INVALID_ARGUMENT", "比較需要相同的球體名稱、幀率與影格範圍。")
    maxima = {"location": 0.0, "velocity": 0.0}
    first = None
    for name, samples in a["tracks"].items():
        for x, y in zip(samples, b["tracks"][name], strict=True):
            for channel in maxima:
                delta = max(abs(p-q) for p, q in zip(x[channel], y[channel], strict=True))
                maxima[channel] = max(maxima[channel], delta)
                if delta > tolerance and (first is None or x["frame"] < first):
                    first = x["frame"]
    return {"left": params["left"], "right": params["right"], "tolerance": tolerance,
            "equal": first is None, "first_difference": first,
            "max_error": max(maxima.values()), "by_channel": maxima,
            "same_digest": a["digest"] == b["digest"]}


def _list(db, options):
    limit = options.get("limit", 20)
    if type(limit) is not int or limit < 1 or limit > 2**63 - 2:
        raise B3DError("INVALID_ARGUMENT", "limit 必須是有效正整數。")
    query = "SELECT run_id FROM sim_runs"
    args = []
    if "cursor" in options:
        row = db.execute("SELECT rowid FROM sim_runs WHERE run_id=?", (options["cursor"],)).fetchone()
        if row is None:
            raise B3DError("INVALID_ARGUMENT", "游標已失效。")
        query += " WHERE rowid < ?"
        args.append(row[0])
    rows = db.execute(query + " ORDER BY rowid DESC LIMIT ?", (*args, limit + 1)).fetchall()
    return {"items": [_summary(r[0], _load(db, r[0])) for r in rows[:limit]],
            "next_cursor": rows[limit-1][0] if len(rows) > limit else None}


def dispatch(root: Path, request: dict) -> dict:
    op, params = request["operation"], request["parameters"]
    with closing(store.connect(root)) as db:
        ensure(db)
        if op == "sim.run":
            return _run(db, params)
        if op == "sim.inspect":
            return _inspect(db, params)
        if op == "sim.list":
            return _list(db, request.get("options", {}))
        if op == "sim.compare":
            return _compare(db, params)
        if op != "sim.bake":
            raise B3DError("NOT_FOUND", "找不到模擬操作。", {"operation": op})
        result = _load(db, params["run_id"])["result"]
    from .sim_bake import bake
    source = {"run_id": params["run_id"], "digest": result["digest"],
              "solver_version": result["solver_version"]}
    response = bake(root, request["targets"][0], result, base_revision=request.get("base_revision"),
                    create_bodies=not params.get("existing", False), provenance={"simulation": source})
    response["simulation"] = source
    return response
