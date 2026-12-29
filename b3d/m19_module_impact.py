"""按候選實際變更列出模組驗收缺口。此版只開放模組探索，不簽發採用資格。"""
from . import B3DError
from .m19state import load

VERSION = "module_impact_v1"

# 各列為文件中的公開驗收編號。按直接模組列完整矩陣，
# 並列出跨模組合約需要的特定案例，不把相鄰模組的案例當成替代驗收。
DOMAINS = {
    "assets": (8, 5, ("M10-A05",)),
    "physics": (9, 7, ("M10-A02", "M15-A04", "M17-A06")),
    "play": (10, 5, ("M15-A02", "M19-A01", "M19-A03")),
    "lighting": (11, 5, ("M16-A03", "M16-A06")),
    "world": (12, 5, ("M14-A02", "M15-A05")),
    "animation": (13, 5, ("M14-A03",)),
    "npc": (14, 6, ("M15-A06",)),
    "network": (15, 6, ("M19-A04", "M20-A02")),
    "advanced": (16, 6, ("M11-A05",)),
    "effects": (17, 8, ("M15-A03",)),
}


def requirements(paths):
    modules = {}
    for path in sorted(set(paths)):
        if path.startswith("game/src/") or path == "game/trial/query.hpp":
            continue
        parts = path.split("/")
        module = parts[1] if len(parts) >= 3 and parts[0] == "game" else "unknown"
        if module not in DOMAINS:
            raise B3DError("PLAN_EXPIRED", "此模組的驗收影響範圍尚未定義。", {"path": path})
        if module not in modules:
            milestone, count, extra = DOMAINS[module]
            tests = [f"M{milestone:02}-A{i:02}" for i in range(1, count + 1)]
            modules[module] = dict(paths=[], tests=tests + list(extra))
        modules[module]["paths"].append(path)
    if not modules:
        return None
    return dict(version=VERSION, modules=modules, qualification="exploration_only")


def _differences(before, after):
    return {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}


def _ancestor_changes(d, base):
    paths, seen = set(), set()
    while base != "baseline":
        if base in seen:
            raise B3DError("PLAN_EXPIRED", "研究候選的基準鏈重複。")
        seen.add(base)
        build = load(d, base)
        if build.get("build_id") != base or not build.get("base_build_id"):
            raise B3DError("PLAN_EXPIRED", "研究候選的基準鏈不完整。")
        base = build["base_build_id"]
        parent = load(d, base)
        paths.update(build["changed_paths"])
        paths.update(_differences(parent["source_files"], build["source_files"]))
    return paths


def extend_plan(plan, d):
    rules = requirements([*plan["changed_paths"], *_ancestor_changes(d, plan["build_id"])])
    if rules:
        plan["module_impact"] = rules
        tests = (case for group in rules["modules"].values() for case in group["tests"])
        plan["affected_tests"] = list(dict.fromkeys([*plan["affected_tests"], *tests]))


def verify_plan(plan, baseline, candidate, d):
    before, after = baseline["source_files"], candidate["source_files"]
    delta = _differences(before, after) | _ancestor_changes(d, baseline["build_id"])
    # 即使補丁內容未變，宣告修改的模組仍需要完整驗收。
    paths = [*delta, *plan.get("changed_paths", []), *candidate.get("changed_paths", [])]
    rules = requirements(paths)
    if rules != plan.get("module_impact"):
        raise B3DError("PLAN_EXPIRED", "研究計畫的模組或驗收版本與建置不符。")
    return rules


def record_gaps(gates, rules):
    tests = (case for group in rules["modules"].values() for case in group["tests"])
    gates["missing_domain_tests"] = list(dict.fromkeys([*gates.get("missing_domain_tests", []), *tests]))
    gates["module_impact"] = rules
    if gates["verdict"] == "pass":
        gates.update(verdict="inconclusive", reason="missing_domain_suite")
