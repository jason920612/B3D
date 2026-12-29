"""逐球獨立求值，以輸入前綴及求解器版本限定可續算的檢查點。"""

import copy
import hashlib
import json
import os
from concurrent.futures import ProcessPoolExecutor

from . import B3DError
from . import sim_physics as physics


def _digest(value):
    payload = json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=False,
                         separators=(",", ":")).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def _cache_digest(result):
    return _digest({key: result[key] for key in
                    ("config", "solver_version", "tracks", "checkpoints", "digest")})


def _verified(previous, solver):
    if not isinstance(previous, dict) or previous.get("solver_version") != solver:
        return False
    try:
        return previous.get("cache_digest") == _cache_digest(previous)
    except (KeyError, TypeError, ValueError, RecursionError):
        return False


def _base(config, body, solver):
    # 取景、材質和檢查點排程不會影響球的運動。球之間無碰撞。
    # normalize 已將有效地板高度寫入各球，獨立地板不受全域地板更改影響。
    common = {k: v for k, v in config.items()
              if k not in ("bodies", "end", "checkpoint_every", "floor")}
    own = {k: v for k, v in body.items() if k not in ("impulses", "color")}
    return _digest([solver, common, own])


def _events(body):
    return {event["frame"]: event["delta_v"] for event in body["impulses"]}


def _first_changed(config, body, old_config, old_body, solver):
    if not old_body or _base(config, body, solver) != _base(old_config, old_body, solver):
        return config["start"]
    old, new = _events(old_body), _events(body)
    for frame in sorted(old.keys() | new.keys()):
        if frame > min(config["end"], old_config["end"]):
            break
        if _digest(old.get(frame)) != _digest(new.get(frame)):
            return frame
    if config["end"] > old_config["end"]:
        return old_config["end"] + 1
    return None


def _evaluate(job):
    config, body, solver, first_changed, old_track, old_checks = job
    start, end = config["start"], config["end"]
    events = _events(body)
    eligible = [c for c in old_checks if c["frame"] <= end and
                (first_changed is None or c["frame"] < first_changed)]
    checkpoint = eligible[-1] if eligible else None
    prefix = _base(config, body, solver)
    track, checks = [], []
    state = resumed = None
    for frame in range(start, end + 1):
        if frame in events:
            prefix = _digest([prefix, frame, events[frame]])
        if checkpoint and frame <= checkpoint["frame"]:
            sample = copy.deepcopy(old_track[frame - start])
            state = {"position": sample["location"], "velocity": sample["velocity"]}
            if frame == checkpoint["frame"]:
                if (checkpoint["solver_version"] != solver or checkpoint["input_digest"] != prefix
                        or any(checkpoint[k] != state[k] for k in state)):
                    return _evaluate((config, body, solver, start, [], []))
                resumed = frame
                state = {k: checkpoint[k] for k in state}
        else:
            state = (physics.initial(config, body) if frame == start
                     else physics.step(config, body, state, frame))
            sample = {"frame": frame, "location": list(state["position"]),
                      "velocity": list(state["velocity"])}
        track.append(sample)
        if (frame - start + 1) % config["checkpoint_every"] == 0 or frame == end:
            checks.append({"frame": frame, "position": list(sample["location"]),
                           "velocity": list(sample["velocity"]), "input_digest": prefix,
                           "solver_version": solver})
    return body["name"], track, checks, {"first_changed": first_changed, "resumed_from": resumed}


def run(config: dict, previous: dict | None = None, workers: int = 1) -> dict:
    """回傳可序列化的模擬結果。軌跡摘要僅含依穩定名稱排序的時間樣本。"""
    if type(workers) is not int or workers < 1:
        raise B3DError("INVALID_ARGUMENT", "workers 必須是正整數")
    config = physics.normalize(config)
    solver = physics.version(config)
    if not _verified(previous, solver):
        previous = {}
    old_config = previous.get("config", {})
    old_bodies = {body["name"]: body for body in old_config.get("bodies", [])}
    jobs = []
    common = {k: v for k, v in config.items() if k != "bodies"}
    for body in sorted(config["bodies"], key=lambda b: b["name"]):
        name = body["name"]
        changed = _first_changed(config, body, old_config, old_bodies.get(name), solver)
        jobs.append((common, body, solver, changed, previous.get("tracks", {}).get(name, []),
                     previous.get("checkpoints", {}).get(name, [])))
    count = min(workers, len(jobs), os.cpu_count() or 1)
    if os.name == "nt":
        count = min(count, 61)  # Windows ProcessPoolExecutor 的控制代碼上限
    if count > 1:
        with ProcessPoolExecutor(max_workers=count) as pool:
            evaluated = list(pool.map(_evaluate, jobs))
    else:
        evaluated = map(_evaluate, jobs)
    tracks, checkpoints, reuse = {}, {}, {}
    for name, track, checks, info in evaluated:
        tracks[name], checkpoints[name], reuse[name] = track, checks, info
    result = {"config": config, "solver_version": solver, "tracks": tracks,
              "checkpoints": checkpoints, "digest": _digest(tracks), "reuse": reuse,
              "workers": count}
    result["cache_digest"] = _cache_digest(result)
    return result
