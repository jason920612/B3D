"""重新量測才會產生資格。受影響領域缺少測量時僅提供探索報告。"""
import getpass
import os
from pathlib import Path
import time
from uuid import uuid4

from . import B3DError
from . import m19bench, m19player, m19profile, m19_module_impact
from .m19state import directory, digest, encoded, file_digest, load, locked, save
from .m19trial import cancelled, check_build, environment, play, verify_files


def _route_comparison(row):
    baseline = row["baseline"]
    modes = ("fixed", "closed_loop")
    def snapshot(trace, key):
        return {k: v for k, v in trace[key].items() if k != "instance_id"}
    row["matching_states"] = all(baseline["states"] == row[mode]["states"] and
                                 baseline["state_fields"] == row[mode]["state_fields"] and
                                 all(snapshot(baseline, k) == snapshot(row[mode], k) for k in ("initial", "last"))
                                 for mode in modes)
    row["matching_decisions"] = all(baseline[key] == row[mode][key] for mode in modes
                                    for key in ("inputs", "authority", "checkpoints", "observations"))
    return dict(world_id=row["world_id"], seed=row["seed"], ticks=baseline["ticks"],
                matching_states=row["matching_states"], matching_decisions=row["matching_decisions"],
                verdicts={k: row[k]["verdict"] for k in ("baseline", *modes)})


def _route(root, request, a, b, plan, stop, *, cases=None, schedule=None):
    if cases is None:
        cases = []
    comparisons = []
    budget = plan["budget"]
    worlds, seeds = plan.get("worlds", ["harbor", "orchard"]), plan.get("seeds", [7, 11, 19])
    if len(set(worlds)) != len(worlds) or len(set(seeds)) != len(seeds):
        raise B3DError("INVALID_ARGUMENT", "世界和種子必須唯一。")
    if schedule is None:
        if 3 * len(worlds) * len(seeds) > budget["max_cases"]:
            raise B3DError("BUDGET_EXCEEDED", "超過研究試玩上限。")
        schedule = [(w, seed) for w in worlds for seed in seeds]
    if 3 * len(schedule) > budget["max_cases"]:
        raise B3DError("BUDGET_EXCEEDED", "超過研究試玩上限。")
    for w, seed in schedule:
        row = {"world_id": w, "seed": seed}
        cases.append(row)
        for name, build in [("baseline", a), ("fixed", b), ("closed_loop", b)]:
            remaining = stop()
            case = dict(world_id=w, seed=seed, build_id=build["build_id"], executable=build["executable"],
                        budget={"max_ticks_per_case": 36000, **budget, "max_wall_seconds": remaining},
                        attempt_id=uuid4().hex,
                        suite_id=plan["suite_id"], policy_id="driver_rules_v1")
            if name == "fixed":
                case["external_frames"] = [x["actions"] for x in row["baseline"]["inputs"]]
            row[name] = play(root, request, case)
        comparisons.append(_route_comparison(row))
    failed = any(not r["matching_states"] or not r["matching_decisions"] or any(r[k]["verdict"] == "fail"
                 for k in ("baseline", "fixed", "closed_loop")) for r in cases)
    return {"cases": cases}, {"verdict": "fail" if failed else "inconclusive",
                              "comparisons": comparisons, "missing_domain_tests": plan["affected_tests"]}


def _stats_only(a, b):
    # 此配置只量測持有人快照的組裝。改動鎖、配置或釋放路徑需要額外的領域測試。
    def boundaries(build):
        source = (Path(build["source_root"]) / "game/src/memory.cpp").read_text(encoding="utf8")
        start = "MemoryStats MemoryBudget::stats() const {\n    std::lock_guard lock(ledger_->mutex);\n"
        end = "\n    return result;\n}"
        prefix, marker, body = source.partition(start)
        if not marker or body.count(end) != 1:
            return None
        return prefix, body.split(end)[1]
    original = boundaries(a)
    return original is not None and original == boundaries(b)


def _full(root, request, a, b, plan, stop):
    from . import m19impact, m19memory
    raw = dict(cases=[], profile=plan.get("validation_profile"), budget=plan["budget"])
    gates = dict(verdict="inconclusive", missing_domain_tests=list(plan["affected_tests"])+[m19profile.PROFILE])
    issue = m19profile.preflight(a, b, plan)
    if issue:
        return raw, dict(gates, reason=issue)
    try:
        if not _stats_only(a, b):
            return raw, dict(gates, reason="unsupported_memory_change")
        _, route = _route(root, request, a, b, plan, stop, cases=raw["cases"], schedule=m19profile.schedule())
        gates["comparisons"] = route["comparisons"]
        gates["coverage"] = m19profile.coverage(raw["cases"], a, b)
        if route["verdict"] == "fail":
            return raw, dict(gates, verdict="fail", reason="route_mismatch")
        if not gates["coverage"]["complete"]:
            return raw, dict(gates, reason="incomplete_coverage")
        gates["missing_domain_tests"] = ["M06", "M19-A03", "memory_test", m19profile.PROFILE]
        raw["impact"], impact = m19impact.check(root, request, a, b, plan, stop)
        gates["impact"] = impact
        if impact["verdict"] != "pass":
            return raw, dict(gates, verdict=impact["verdict"], reason=impact["reason"])
        gates["missing_domain_tests"] = [m19profile.PROFILE]
        # 啟動計時前先檢查正確性證據能否保存。
        if len(encoded(raw)) > plan["budget"]["max_storage_bytes"]:
            return raw, dict(gates, reason="storage_budget")
        raw["performance"], performance = m19memory.paired(a, b, plan, stop)
        gates["performance"] = performance
        stop()
        if performance["verdict"] != "pass":
            return raw, dict(gates, verdict=performance["verdict"],
                             reason=performance.get("reason", "performance_threshold"))
        return raw, dict(gates, verdict="pass", reason="qualified", missing_domain_tests=[])
    except B3DError as exc:
        if exc.code == "CANCELLED":
            raise
        raw["diagnostic"] = dict(message=str(exc), details=exc.details)
        return raw, dict(gates, verdict="fail" if exc.code == "EXECUTION_FAILED" else "inconclusive", reason=exc.code)
    except (OSError, KeyError, ValueError, TypeError, IndexError) as exc:
        raw["diagnostic"] = str(exc)
        return raw, dict(gates, reason="incomplete_measurements")


def _references(d, a, b, plan):
    refs = {}
    for build in (a, b):
        refs.update(build["artifacts"])
        refs.update({str(Path(build["source_root"])/p): h for p, h in build["source_files"].items()})
    for key in (a["build_id"], b["build_id"], plan["research_plan_id"], plan["patch_id"]):
        path = d / (key + ".json")
        refs[str(path)] = file_digest(path)
    judge = m19bench if b["modules"] == ["trial"] else m19player
    if b["modules"] == ["npc_clearance"]:
        from . import m19scorervalidation as judge
    modules = [__file__, judge.__file__, m19_module_impact.__file__]
    if plan["gates"].get("profile") == m19profile.PROFILE:
        from . import m19impact, m19memory, m19trial
        modules.extend(m.__file__ for m in (m19profile, m19impact, m19memory, m19bench, m19trial))
    for module in modules:
        refs[str(module)] = file_digest(module)
    return refs


def validate(root, request):
    d = directory(root, request)
    build_id = request["targets"][0]
    pid = request["parameters"]["research_plan_id"]
    b, plan = load(d, build_id), load(d, pid)
    if not build_id.startswith("candidate-") or b.get("research_plan_id") != pid or plan.get("research_plan_id") != pid:
        raise B3DError("PLAN_EXPIRED", "候選與研究計畫不符。")
    a = load(d, plan["build_id"])
    vid = "validation-" + uuid4().hex
    with locked(d):
        latest = load(d, "validations", {})
        latest[build_id] = vid
        save(d, "validations", latest)
    check_build(a)
    check_build(b)
    if (a["source_digest"] != plan["source_digest"] or b["source_digest"] != plan["candidate_source_digest"]
            or b["base_build_id"] != a["build_id"]):
        raise B3DError("PLAN_EXPIRED", "候選或基準來源已變動。")
    rules = m19_module_impact.verify_plan(plan, a, b, d)
    refs = _references(d, a, b, plan)
    verify_files(refs)
    budget = plan["budget"]
    deadline = time.monotonic() + budget["max_wall_seconds"]

    def stop():
        if cancelled(d, request):
            raise B3DError("CANCELLED", "研究驗證已取消。")
        left = deadline-time.monotonic()
        if left <= 0:
            raise B3DError("BUDGET_EXCEEDED", "研究驗證超過時間限制。")
        return left

    suite = plan["suite_id"]
    full = plan["gates"].get("profile") == m19profile.PROFILE
    try:
        if a["toolchain_digest"] != b["toolchain_digest"] or a["dependencies"] != b["dependencies"]:
            raw, gates = {}, {"verdict": "inconclusive", "reason": "environment_changed"}
        elif b["modules"] == ["npc_clearance"] and suite == "npc_clearance_v1":
            from . import m19scorervalidation
            raw, gates = m19scorervalidation.paired(a, b, plan, stop)
        elif full:
            raw, gates = _full(root, request, a, b, plan, stop)
        elif b["modules"] == ["trial"] and suite == "collision_v1" and b["changed_paths"] == ["game/trial/query.hpp"]:
            raw, gates = m19bench.paired(a, b, plan, stop)
            if set(plan["gates"]) - {"pairs"}:
                gates.update(verdict="inconclusive", reason="unknown_gates")
        elif "play" in b["modules"] and "trial" in b["modules"] and suite in (
                "lighthouse_route_v1", "lighthouse_layout_v1"):
            raw, gates = _route(root, request, a, b, plan, stop)
        else:
            raw, gates = {}, {"verdict": "inconclusive", "reason": "missing_domain_suite"}
    except B3DError as exc:
        if exc.code == "CANCELLED":
            raise
        raw, gates = {"diagnostic": str(exc), "details": exc.details}, {
            "verdict": "fail" if exc.code == "EXECUTION_FAILED" else "inconclusive", "reason": exc.code}
    if len(encoded(raw)) > budget["max_storage_bytes"]:
        raw, gates = {}, {"verdict": "inconclusive", "reason": "storage_budget"}
    if full and gates["verdict"] == "pass" and time.monotonic() >= deadline:
        gates.update(verdict="inconclusive", reason="BUDGET_EXCEEDED")
    if rules:
        m19_module_impact.record_gaps(gates, rules)
    raw_id = "raw-" + vid
    save(d, raw_id, raw)
    checksum = digest(raw)
    refs[str(d/(raw_id + ".json"))] = checksum
    verify_files(refs)
    report = dict(validation_id=vid, build_id=build_id, research_plan_id=pid, suite_id=suite,
                  source_digest=b["source_digest"], baseline=a["build_id"], toolchain=b["toolchain"],
                  dependencies=b["dependencies"], environment=environment(), artifacts=refs, raw_id=raw_id,
                  raw_digest=checksum, gates=gates, verdict=gates["verdict"], eligible=gates["verdict"]=="pass",
                  scope="headless_memory" if full else (
                      "isolated_benchmark" if b["modules"] == ["trial"] else "game_exploration"),
                  reproduce={"operation": "game.research.validate", "targets": [build_id],
                             "parameters": {"research_plan_id": pid}, "build_command": b["command"]})
    if rules:
        report["scope"] = "game_exploration"
    if full:
        report["reproduce"].update(profile=plan.get("validation_profile"), baseline_command=a["command"],
                                   baseline_source_digest=a["source_digest"], patch_id=plan["patch_id"])
    with locked(d):
        if load(d, "validations")[build_id] != vid or cancelled(d, request):
            raise B3DError("PLAN_EXPIRED", "已取消或已有較新驗證。")
        save(d, vid, report)
        seals = load(d, "report_digests", {})
        seals[vid] = digest(report)
        save(d, "report_digests", seals)
    return report


def verify_report(d, target, vid, current):
    if load(d, "validations", {}).get(target) != vid:
        raise B3DError("PLAN_EXPIRED", "必須使用最新驗證。")
    report = load(d, vid, {})
    if (digest(report) != load(d, "report_digests", {}).get(vid)
            or report.get("build_id") != target or not report.get("eligible")
            or report.get("gates", {}).get("module_impact")
            or report["environment"] != environment() or report["baseline"] != current):
        raise B3DError("PLAN_EXPIRED", "候選不具有效資格。")
    verify_files(report["artifacts"])
    return report


def _switch(root, request, rollback):
    d, p = directory(root, request), request["parameters"]
    channel, target = p["channel"], request["targets"][0]
    action = "rollback" if rollback else "promote"
    with locked(d):
        if action not in os.getenv("B3D_RESEARCH_GRANTS", "").split(","):
            raise B3DError("PERMISSION_DENIED", "未授權此通道操作。", {"grant": action})
        channels = load(d, "channels", {"history": []})
        current, history = channels.get(channel, "baseline"), channels["history"]
        if current != p["expected"] or target == current:
            raise B3DError("REVISION_CONFLICT", "通道已變更或目標已啟用。", {"current": current})
        if rollback:
            if not any(e["previous"] == target and e["channel"] == channel for e in history):
                raise B3DError("PLAN_EXPIRED", "該通道沒有此回退點。")
        else:
            vid = p["validation_id"]
            verify_report(d, target, vid, current)
            if channel == "stable" and not any(e["channel"] == "preview" and e["previous"] == target
                                               and e["action"] == "rollback" for e in history):
                raise B3DError("PLAN_EXPIRED", "請先在預覽通道演練回退。")
        build = load(d, target)
        check_build(build)
        verify_files({str(Path(build["source_root"])/p): h for p,h in build["source_files"].items()})
        event = dict(channel=channel, action=action, previous=current, build_id=target, actor=getpass.getuser(),
                     validation_id=p.get("validation_id"), time=time.time(), existing_instances="unchanged",
                     saves="preserved_on_original_timeline")
        history.append(event)
        channels[channel] = target
        save(d, "channels", channels)
    return event


def promote(root, request):
    return _switch(root, request, False)


def rollback(root, request):
    return _switch(root, request, True)
