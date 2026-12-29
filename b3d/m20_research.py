"""M19 研究證據在 M20 的本機複驗與公開摘要。"""
from pathlib import Path
import re

from . import B3DError, m19profile, m19validation
from .m19state import digest, load
from .m19trial import verify_files

HOST = ".runtime/game/build/b3d-game.exe"


def _require(ok):
    if not ok:
        raise B3DError("PLAN_EXPIRED", "研究證據、重現紀錄或候選來源不符。")


def _binding(row, candidate, scope, platform):
    host = row["files"].get(HOST)
    reason = None
    if scope != "headless_memory":
        reason = "isolated_benchmark"
    elif row["platform"] != platform:
        reason = "different_platform"
    elif row["product"] != "editor" or not host:
        reason = "no_editor_host"
    elif host != candidate["sha256"]:
        reason = "different_host"
    return dict(product=row["product"], platform=row["platform"], host_sha256=host,
                status="unbound" if reason else "editor_host_sha256_match", reason=reason)


def _reproduction(report, plan, a, b):
    validate = dict(operation="game.research.validate", targets=[b["build_id"]],
                    parameters={"research_plan_id": plan["research_plan_id"]})
    expected = dict(validate, build_command=b["command"])
    gates = report["gates"]
    if report["scope"] == "headless_memory":
        _require(plan["gates"].get("profile") == m19profile.PROFILE
                 and m19profile.preflight(a, b, plan) is None
                 and m19validation._stats_only(a, b)
                 and Path(b["executable"]).name in ("b3d-game.exe", "b3d-game")
                 and not gates["missing_domain_tests"] and gates["coverage"]["complete"]
                 and gates["impact"]["verdict"] == gates["performance"]["verdict"] == "pass")
        for mode in ("single", "dual"):
            result = gates["performance"][mode]
            _require(result["verdict"] == "pass" and result["wrong_observations"] == 0
                     and result["pairs"] == plan["gates"].get("pairs", 10))
        expected.update(profile=plan["validation_profile"], baseline_command=a["command"],
                        baseline_source_digest=a["source_digest"], patch_id=plan["patch_id"])
    else:
        _require(report["scope"] == "isolated_benchmark" and b["modules"] == ["trial"]
                 and plan["suite_id"] == "collision_v1" and gates["wrong_hits"] == 0
                 and gates["pairs"] == plan["gates"].get("pairs", 10) >= 10)
    _require(b["command"] and report["reproduce"] == expected)
    return validate


def summarize(d, vid, locks):
    """呼叫端持有 M19 分支鎖。只讀取證據，不執行研究程式或授予執行權。"""
    try:
        return _summarize(d, vid, locks)
    except (KeyError, TypeError, ValueError, AttributeError, OSError) as exc:
        raise B3DError("PLAN_EXPIRED", "研究記錄或必要檔案不完整。") from exc


def _summarize(d, vid, locks):
    _require(re.fullmatch("validation-[0-9a-f]{32}", vid))
    record = load(d, vid)
    bid, pid = record["build_id"], record["research_plan_id"]
    _require(re.fullmatch("candidate-[0-9a-f]{32}", bid) and re.fullmatch("rp-[0-9a-f]{32}", pid))
    report = m19validation.verify_report(d, bid, vid, record["baseline"])
    _require(report["validation_id"] == vid and report["eligible"] is True
             and re.fullmatch("baseline|candidate-[0-9a-f]{32}", report["baseline"])
             and report["verdict"] == report["gates"]["verdict"] == "pass"
             and report["raw_id"] == "raw-" + vid and report["research_plan_id"] == pid)
    plan, b = load(d, pid), load(d, bid)
    a, patch = load(d, report["baseline"]), load(d, plan["patch_id"])
    _require(a["build_id"] == report["baseline"] == b["base_build_id"] == plan["build_id"] == patch["build_id"]
             and b["build_id"] == bid and b["research_plan_id"] == plan["research_plan_id"] == pid
             and b["patch_id"] == patch["patch_id"] == plan["patch_id"]
             and patch["patch_id"] == "patch-" + digest({k:v for k,v in patch.items() if k != "patch_id"})
             and a["modules"] == b["modules"] == plan["modules"] == patch["modules"]
             and a["source_files"] == plan["read_set"]
             and a["source_digest"] == plan["source_digest"] == patch["source_digest"]
             and b["source_digest"] == report["source_digest"] == plan["candidate_source_digest"]
             == patch["candidate_source_digest"] and plan["suite_id"] == report["suite_id"])
    for build in (a, b):
        _require(build["source_digest"] == digest(dict(modules=build["modules"], files=build["source_files"]))
                 and build["sha256"] == build["artifacts"][build["executable"]]
                 and build["dependencies"] == report["dependencies"]
                 and build["toolchain"] == report["toolchain"]
                 and build["toolchain_digest"] == digest(report["toolchain"]))
    tools = b["toolchain"].get("binaries", b["toolchain"])
    binaries = {v["path"]: v["sha256"] for v in tools.values() if isinstance(v, dict)}
    _require(binaries)
    verify_files(binaries)
    refs = m19validation._references(d, a, b, plan)
    refs[str(d/(report["raw_id"] + ".json"))] = report["raw_digest"]
    _require(refs == report["artifacts"])
    reproduce = _reproduction(report, plan, a, b)
    scope = report["scope"]
    env = report["environment"]
    platform = "windows-x64" if env["platform"].startswith("Windows") else "linux-x64"
    # 原命令可能含使用者目錄。索引只保留重驗請求與可回查本機清單的摘要。
    return dict(validation_id=vid, digest=digest(report), scope=scope, research_eligible=True,
                verdict=report["verdict"], release_qualified=False, external_distribution=False,
                build_id=bid, build_digest=digest(b), executable_sha256=b["sha256"],
                baseline=a["build_id"], baseline_digest=digest(a), baseline_source_digest=a["source_digest"],
                source_digest=b["source_digest"], modules=b["modules"],
                patch_id=patch["patch_id"], research_plan_id=pid, research_plan_digest=digest(plan),
                environment_digest=digest(env), platform=platform, toolchain_digest=b["toolchain_digest"],
                dependencies_digest=digest(b["dependencies"]), suite_id=report["suite_id"],
                gates_digest=digest(report["gates"]), raw_id=report["raw_id"], raw_digest=report["raw_digest"],
                build_command_digest=digest(b["command"]), reproduce=reproduce,
                bindings=[_binding(row, b, scope, platform) for row in locks])
