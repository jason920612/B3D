"""指定記憶體研究的保留案例、實驗條件和不允許抵銷的正確性閘。"""
import math
from pathlib import Path

from . import m19player
from .m19source import DEFAULT
from .m19state import digest, file_digest

PROFILE = "memory_stats_v1"
WORLDS = ["harbor", "orchard"]
SEEDS = [7, 11, 19]
# 兩個額外的門位置均未出現在公開六局中，只供最終驗證。
HELD_OUT = {"harbor": 41, "orchard": 44}
MODES = ("baseline", "fixed", "closed_loop")


def contract():
    return dict(profile=PROFILE, modules=DEFAULT, changed_paths=["game/src/memory.cpp"],
                suite_id="lighthouse_layout_v1", worlds=WORLDS, seeds=SEEDS, held_out=HELD_OUT,
                counterexamples=["lighthouse_rain_blocked_v1"], min_pairs=10,
                fixed_cases=36, cases_per_pair=4, min_instances=2,
                policy_digest=file_digest(m19player.__file__), protocol_digest=file_digest(__file__),
                allowed_differences=["instance_id", "build_id", "binary", "input_source"],
                max_interval_upper_exclusive=.95, max_peak_ratio=1.05)


def schedule():
    return [(w, s) for w in WORLDS for s in SEEDS] + list(HELD_OUT.items())


def preflight(a, b, plan):
    rules = contract()
    if plan.get("validation_profile") != rules:
        return "profile_changed"
    if (any(plan.get(k, rules[k]) != rules[k] for k in
            ("changed_paths", "modules", "suite_id", "worlds", "seeds", "counterexamples"))
            or b["changed_paths"] != rules["changed_paths"]):
        return "unsupported_impact"
    if set(plan["gates"]) - {"profile", "pairs"}:
        return "unknown_gates"
    for build in (a, b):
        files = build["source_files"]
        if (build["modules"] != DEFAULT or build["source_digest"] != digest({"modules": DEFAULT, "files": files})
                or not {"game/tests/memory_test.cpp", "game/trial/memory_probe.cpp",
                        "game/src/memory.cpp"}.issubset(files)):
            return "source_mismatch"
        if (not all(build.get(k) in build["artifacts"] for k in ("executable", "memory_probe", "memory_test"))
                or len({Path(build[k]).resolve() for k in ("executable", "memory_probe", "memory_test")}) != 3):
            return "missing_probes"
    before, after = a["source_files"], b["source_files"]
    if (before != plan["read_set"] or before.keys() != after.keys()
            or [k for k in before if before[k] != after[k]] != rules["changed_paths"]):
        return "unmeasured_change"
    count = plan["gates"].get("pairs", 10)
    if type(count) is not int or not 1 <= count <= 100:
        return "invalid_pairs"
    budget = plan["budget"]
    if count < rules["min_pairs"]:
        return "insufficient_pairs"
    if budget["max_cases"] < rules["fixed_cases"] + rules["cases_per_pair"] * count:
        return "case_budget"
    if budget.get("max_instances", 2) < rules["min_instances"]:
        return "concurrency_budget"
    if budget.get("max_ticks_per_case", 36000) < 480:
        return "tick_budget"


def coverage(cases, a, b):
    ids, doors, paths, weather = set(), set(), set(), set()
    worlds = {w: {} for w in WORLDS}
    for w in WORLDS:
        for mode in MODES:
            traces = [row[mode] for row in cases if row["world_id"] == w]
            events = set().union(*(t["events"] for t in traces))
            worlds[w][mode] = dict(cases=len(traces), successes=sum(t["verdict"] == "pass" for t in traces),
                                   failures=[t["reason"] for t in traces if t["verdict"] != "pass"],
                                   ticks=[t["ticks"] for t in traces], covered=sorted(events),
                                   required=m19player.ROUTE)
    complete = [(r["world_id"], r["seed"]) for r in cases] == schedule()
    for row in cases:
        baseline = row["baseline"]
        for mode in MODES:
            t, build = row[mode], (a if mode == "baseline" else b)
            ids.add(t["instance_id"])
            complete &= (t["verdict"] == "pass" and t["reason"] == "returned" and t["reward_count"] == 1
                         and t["events"] == m19player.ROUTE and t["ticks"] == len(t["states"]) == len(t["inputs"])
                         and t["lock"]["binary"] == build["sha256"] and t["lock"]["build_id"] == build["build_id"]
                         and t["environment"] == baseline["environment"]
                         and t["lock"]["parameters"] == baseline["lock"]["parameters"])
        initial = baseline["initial"]
        weather.add(initial["weather"])
        x = initial["door_bindings"]["warehouse_door"]["center_m"][0]
        doors.add(x)
        column = baseline["state_fields"].index("position_m")
        paths.add(digest([s[column] for s in baseline["states"]]))
        opened = [e for e in baseline["authority"] if e["type"] == "interaction.resolved"
                  and e["target"] == "warehouse_door" and e["result"] == "success"]
        complete &= len(opened) == 1 and math.isclose(x-opened[0]["position_m"][0], .38, abs_tol=1e-8)
    complete &= (len(ids) == len(schedule())*3 and len(paths) == len(doors) == len(schedule())
                 and weather == {"rain", "clear"})
    return dict(complete=complete, worlds=worlds, instances=len(ids), distinct_trajectories=len(paths),
                door_centers=sorted(doors), weather=sorted(weather), held_out=HELD_OUT)
