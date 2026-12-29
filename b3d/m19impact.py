"""完整宿主修改 memory.cpp 時的雙版本反例，所有執行均使用暫存工作區。"""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from . import B3DError
from .game import _invoke
from .m19player import _difference
from .m19state import digest, encoded, file_digest
from .m19trial import play


IMPACT_CASES = 12  # 每版獨立測試、多實例、原局、回放、縮減與擾動


def _memory(build, stop, evidence):
    exe = Path(build["memory_test"])
    checksum = file_digest(exe)
    if build["artifacts"].get(str(exe)) != checksum:
        raise B3DError("PLAN_EXPIRED", "獨立記憶體測試與建置鎖不符。")
    with TemporaryDirectory(prefix="memory-") as tmp:
        result = subprocess.run([str(exe.resolve())], cwd=tmp, capture_output=True, timeout=stop())
    evidence.update(sha256=checksum, exit_code=result.returncode,
                    stdout=result.stdout.decode(errors="replace"), stderr=result.stderr.decode(errors="replace"))
    return (result.returncode == 0 and file_digest(exe) == checksum and
            evidence["stdout"].strip() == "memory: shared pages, COW, retention, scratch and quota OK")


def _multiverse(build, stop, evidence):
    exe = Path(build["executable"]).resolve()
    with TemporaryDirectory(prefix="multiverse-") as tmp:
        def run(operation, targets, **params):
            envelope = dict(protocol="1.0", request_id=uuid4().hex, workspace="trial", branch="main",
                            operation="game.runtime." + operation, targets=targets, parameters=params)
            code, reply = _invoke(["--root", tmp], encoded(envelope) + b"\n", timeout=stop(), binary=exe)
            evidence[operation] = dict(request=envelope, reply=reply, exit_code=code)
            if reply["request_id"] != envelope["request_id"]:
                raise B3DError("WORKER_LOST", "宿主回應不屬於本次要求。")
            if reply["success"] and code == 0 and operation != "step":
                return reply["result"]
            if (operation == "step" and not reply["success"] and code == 8
                    and reply["error"]["code"] == "PARTIAL"):
                return reply["error"]["details"]
            raise B3DError("EXECUTION_FAILED", "多實例記憶體額度判定不符。")

        worlds = ["island", "city"]
        before = run("create", worlds, fixture="counter")["items"]
        ids = [item["instance_id"] for item in before]
        if len(set(ids)) != 2 or [i["world_id"] for i in before] != worlds:
            return False
        limit = 32 * 1024**2
        demands = {ids[0]: {"memory_bytes": limit}, ids[1]: {"memory_bytes": limit + 1}}
        step = run("step", ids, ticks=60, expected_tick=0,
                   scheduler=dict(slots=2, memory_bytes=limit, demands=demands))
        after = run("inspect", ids)["items"]
        good, bad = step["items"]
        metrics = step["metrics"]
        return (all(item["tick"] == item["counter"] == 0 for item in before)
                and [i["instance_id"] for i in after] == ids
                and [i["target"] for i in step["items"]] == ids
                and good["committed"] == after[0]["tick"] == after[0]["counter"] == 60
                and after[0]["digest"] == good["digest"] != before[0]["digest"]
                and after[1]["tick"] == after[1]["counter"] == 0
                and after[1]["digest"] == before[1]["digest"]
                and bad["error"]["code"] == "RESOURCE_EXHAUSTED"
                and bad["error"]["details"]["shortage"]["memory_bytes"] == 1
                and metrics["timeline"][1]["start_us"] is None
                and metrics["peak_memory_bytes"] == limit and metrics["reserved_bytes"] == 0
                and metrics["succeeded"] == metrics["failed"] == 1)


def _trace(report):
    trace = {k: report[k] for k in ("states", "state_fields", "authority", "observations", "inputs")}
    for key in ("initial", "last"):
        trace[key] = {k: v for k, v in report[key].items() if k != "instance_id"}
    return trace


def _rain(root, request, build, stop, evidence):
    def run(name, frames=None):
        case = dict(world_id="harbor", suite_id="lighthouse_rain_blocked_v1", seed=7,
                    build_id=build["build_id"], executable=build["executable"], policy_id="driver_rules_v1",
                    budget=dict(max_ticks_per_case=404, max_wall_seconds=stop()), external_frames=frames)
        report = play(root, request, case)
        evidence[name] = report
        return report

    original = run("original")
    if (original["ticks"] != 403 or original["stop_reason"] != "no_progress"
            or original["initial"]["world_id"] != "harbor" or original["initial"]["seed"] != 7
            or original["initial"]["weather"] != "rain" or not original["initial"]["sealed_door"]
            or original["reason"] != "door_sealed" or original["failure_event"]["tick"] != 119):
        return False
    frames = [i["actions"] for i in original["inputs"]]
    replay = run("replay", frames)
    reduced = run("reduced", frames[:119])
    tick = next((i["target_tick"] for i in original["inputs"]
                 if any(a["action"] == "move" for a in i["actions"])), None)
    if tick != 3 or len(frames) != 403:
        return False
    altered = frames.copy()
    altered[tick - 1] = []
    changed = run("changed", altered)
    diff = evidence["first_divergence"] = _difference(original, changed)
    for report, expected in ((original, frames), (replay, frames), (reduced, frames[:119]), (changed, altered)):
        if (report["lock"] != original["lock"] or report["lock"]["binary"] != build["sha256"]
                or report["ticks"] != len(expected) or len(report["states"]) != len(expected)
                or [row[0] for row in report["states"]] != list(range(1, len(expected) + 1))
                or [row["target_tick"] for row in report["inputs"]] != list(range(1, len(expected) + 1))
                or [row["actions"] for row in report["inputs"]] != expected):
            return False
    return (all(r["verdict"] == "fail" and r["reason"] == "door_sealed"
                and r["failure_event"] == original["failure_event"] for r in (original, replay, reduced))
            and _trace(original) == _trace(replay) and reduced["states"] == original["states"][:119]
            and reduced["authority"] == [e for e in original["authority"] if e["tick"] <= 119]
            and diff is not None and diff["tick"] == tick and diff["field"] == "position_m")


def check(root, request, a, b, plan, stop):
    raw = {}
    gates = dict(verdict="inconclusive", memory_test=False, multiverse_budget=False,
                 rain_blocked=False, matching_builds=False)
    try:
        budget = plan["budget"]
        if (budget["max_cases"] < IMPACT_CASES or budget.get("max_instances", 2) < 2
                or budget.get("max_ticks_per_case", 36000) < 404):
            return {"budget": budget}, dict(gates, reason="impact_budget")
        for role, build in (("baseline", a), ("candidate", b)):
            row = raw[role] = dict(build_id=build["build_id"], memory_test={}, multiverse_budget={}, rain_blocked={})
            row["checks"] = checks = {}
            checks["memory_test"] = _memory(build, stop, row["memory_test"])
            checks["multiverse_budget"] = _multiverse(build, stop, row["multiverse_budget"])
            checks["rain_blocked"] = _rain(root, request, build, stop, row["rain_blocked"])
            if all(checks.values()):
                states = row["multiverse_budget"]["inspect"]["reply"]["result"]["items"]
                row["comparison"] = digest(dict(counters=[i["digest"] for i in states],
                                                rain=[_trace(row["rain_blocked"][k])
                                                      for k in ("original", "replay", "reduced", "changed")]))
        stop()
        for key in ("memory_test", "multiverse_budget", "rain_blocked"):
            gates[key] = all(row["checks"][key] for row in raw.values())
        gates["matching_builds"] = ("comparison" in raw["baseline"] and
                                    raw["baseline"]["comparison"] == raw["candidate"].get("comparison"))
        failed = next((k for k, value in gates.items() if value is False), None)
        gates.update(verdict="fail" if failed else "pass", reason=failed or "consistent")
    except B3DError as exc:
        if exc.code == "CANCELLED":
            raise
        raw["diagnostic"] = dict(message=str(exc), details=exc.details)
        gates.update(verdict="fail" if exc.code == "EXECUTION_FAILED" else "inconclusive", reason=exc.code)
    except (OSError, subprocess.TimeoutExpired, KeyError, TypeError, ValueError, IndexError) as exc:
        raw["diagnostic"] = str(exc)
        gates["reason"] = "missing_impact_evidence"
    return raw, gates
