"""M14 評分器的配對探索。比較決策及同版重播，不授予發行或預覽資格。"""
from math import hypot, isfinite
from pathlib import Path
from tempfile import TemporaryDirectory

from . import B3DError
from .game import _invoke
from .m19source import SCORER, SCORER_ABI, SCORER_PATH
from .m19state import digest, encoded


def _require(condition, message):
    if not condition:
        raise B3DError("EXECUTION_FAILED", message)


def _frame(item, tick, lock, offset):
    reg = item["registration"]
    _require(item["target"] == "crossing" and item["tick"] == tick and
             item["steer_module"] == reg["module_id"] == "clearance.v1" and
             reg["implementation"] == "linked" and reg["abi"] == 1 and
             all(reg[k] == lock[k] for k in ("platform", "digest", "binary_sha256")),
             "研究宿主回報的評分器或快照與建置鎖不符。")
    velocities = {actor["entity_id"]: actor["velocity_mps"] for actor in item["items"]}
    _require(len(item["items"]) == 2 and velocities["van"] == [0, 0, 0], "障礙物速度無效。")
    x, y, z = velocities["walker"]
    _require(all(type(v) in (int, float) and isfinite(v) for v in (x, y, z))
             and z == 0 and hypot(x, y) <= 4 + 1e-10, "無效的避障速度。")
    # 以常速投影核對宿主的 0.8 秒預測窗。此檢查不代表已執行 M9 掃掠。
    closest = min(.8, max(0., (1.5*x + offset*y) / max(1e-12, x*x + y*y)))
    gap = hypot(1.5 - x*closest, offset - y*closest) - .6
    _require(gap >= 0, "行人預測軌跡與車輛重疊。")
    return dict(tick=tick, velocity_mps=[x, y, z], minimum_gap_m=gap, response_digest=digest(item))


def _run(build, stop):
    lock = build["steering_policy"]
    frames = []
    with TemporaryDirectory(prefix="m19-steer-") as root:
        # 兩個固定輸入為擦身及正面接近。第二步不重送版本，檢查跨程序沿用。
        for tick, offset in enumerate((.7, 0.), 1):
            params = dict(tick=tick, agents=[
                dict(entity_id="walker", position_m=[0, 0, 0], velocity_mps=[4, 0, 0],
                     desired_mps=[4, 0, 0], acceleration_mps2=240, turn_radps=190, radius_m=.3),
                dict(entity_id="van", kind="vehicle", position_m=[1.5, offset, 0], radius_m=.3)])
            if tick == 1:
                params.update(steer_module="clearance.v1", steer_module_sha256=lock["digest"])
            packet = dict(protocol="1.0", request_id=f"steer-{tick}", operation="game.crowd.steer",
                          targets=["crossing"], parameters=params)
            code, reply = _invoke(["--root", root], encoded(packet) + b"\n",
                                  binary=Path(build["executable"]), timeout=stop())
            stop()
            _require(reply["request_id"] == packet["request_id"], "研究試驗回應識別碼不符。")
            if code or not reply.get("success"):
                error = reply.get("error", {})
                raise B3DError("EXECUTION_FAILED", error.get("message", "原生避障試驗失敗。"),
                               {"tick": tick, "native_code": error.get("code"), "exit_code": code})
            item, = reply["result"]["items"]
            frames.append(dict(input=params, result=_frame(item, tick, lock, offset)))
    return frames


def _locked(build):
    lock = build.get("steering_policy", {})
    files, artifacts = build["source_files"], build["artifacts"]
    return (build["modules"] == SCORER and SCORER_PATH in files and SCORER_ABI in files
            and files[SCORER_PATH] == lock.get("source_sha256")
            and files[SCORER_ABI] == lock.get("header_sha256")
            and lock.get("library") in artifacts and lock.get("registration") in artifacts
            and artifacts[lock["library"]] == lock.get("binary_sha256"))


def paired(a, b, plan, stop):
    budget = plan["budget"]
    if budget["max_cases"] < 4 or budget.get("max_ticks_per_case", 2) < 2 or budget.get("max_instances", 1) < 1:
        raise B3DError("BUDGET_EXCEEDED", "配對試驗需要四個案例，每例兩步，依序執行。")
    if (not _locked(a) or not _locked(b) or
            b["steering_policy"].get("digest") != plan.get("candidate_steering_policy", {}).get("digest")):
        raise B3DError("PLAN_EXPIRED", "計畫與實際評分器不符。")
    raw, steering = {}, {}
    for name, build in (("baseline", a), ("candidate", b)):
        row = raw[name] = dict(build_id=build["build_id"], executable_sha256=build["sha256"])
        try:
            row["first"] = _run(build, stop)
            row["replay"] = _run(build, stop)
            _require(row["first"] == row["replay"], "相同評分器的避障重播結果不符。")
            steering[name] = [f["result"]["velocity_mps"] for f in row["first"]]
        except B3DError as exc:
            if exc.code != "EXECUTION_FAILED":
                raise
            row["diagnostic"] = dict(message=str(exc), details=exc.details)
            return raw, dict(verdict="fail", reason="steering_failed", failed_build=name)
        except (KeyError, TypeError, ValueError, OverflowError, OSError) as exc:
            row["diagnostic"] = str(exc)
            return raw, dict(verdict="fail", reason="invalid_steering_result", failed_build=name)
    steering.update(changed=steering["baseline"] != steering["candidate"], replay_equal=True)
    return raw, dict(verdict="inconclusive", reason="missing_domain_suite", steering=steering)
