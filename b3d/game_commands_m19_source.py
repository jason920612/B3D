"""M19 來源研究與唯讀卡點分析的 CLI 契約。"""
from .game_commands import POS, TEXT, UINT, native_operation, record


def execute(root, request):
    from .m19source import execute as run
    return run(root, request)


def command(description, params, schema, result, *, target="build", writes=False, persistent=False):
    return native_operation(description, schema, params, tuple(params), target=target,
                            example_target={"build": "baseline", "research_plan": "rp-example",
                                            "analyzer": "door@1"}.get(target),
                            result=result, writes=writes, persistent=persistent,
                            runtime="python", handler=execute)


def array(items):
    return {"type": "array", "items": items, "minItems": 1}


MODULES = {**array({**TEXT, "pattern": "^[a-z][a-z0-9_]*$"}), "uniqueItems": True}
OBJECT = {"type": "object"}
LIST = {"type": "array"}
BUDGET = record({k: POS for k in ("max_wall_seconds", "max_instances", "max_ticks_per_case",
                                  "max_storage_bytes", "max_candidates", "max_cases")})
CHANGE = record({"path": TEXT, "action": {"enum": ["add", "replace", "delete"]},
                 "old_digest": {"type": ["string", "null"]}, "content": {"type": "string"}},
                ("path", "action", "old_digest"))
SAMPLE = record({"tick": UINT, "checkpoint": TEXT}, ("tick", "checkpoint"))
COMMANDS = {
    "game.research.source": command(
        "分頁讀取遊戲建置來源。paths 為空時列出清單，editable 標示可修改的原生檔案。"
        '選配 modules=["npc_clearance"] 使用 physics、npc 及 clearance.v1。既有基準鎖定其他模組時另開分支。',
        {"paths": ["game/src/queue.cpp"]},
        {"paths": {"type": "array", "items": TEXT}, "cursor": UINT,
         "limit": {**POS, "maximum": 64}, "modules": MODULES},
        {"source_digest": TEXT, "files": LIST, "modules": LIST, "steering_policy": OBJECT}),
    "game.research.patch": command(
        "核對舊內容摘要，保存獨立候選來源差異。npc_clearance 僅允許 replace "
        "game/npc/clearance/clearance.cpp。",
        {"source_digest": "0"*64, "changes": [{"path": "game/src/research.hpp", "action": "add",
                                                "old_digest": None, "content": "#pragma once\n"}]},
        {"source_digest": TEXT, "changes": array(CHANGE), "modules": MODULES},
        {"patch_id": TEXT, "candidate_source_digest": TEXT, "diff": TEXT,
         "candidate_steering_policy": OBJECT}, writes=True),
    "game.research.plan": command(
        "鎖定研究假設、預算、反例、驗收與回退條件。完整無視窗宿主的 memory.cpp 研究可用 "
        "lighthouse_layout_v1 搭配 gates.profile=memory_stats_v1。"
        "npc_clearance 研究指定 suite_id=npc_clearance_v1、gates={}，僅供探索。",
        {"source_digest": "0"*64, "patch_id": "patch-example", "hypothesis": "減少排程配置",
         "suite_id": "lighthouse_route_v1", "budget": {"max_wall_seconds": 900},
         "gates": {"pairs": 10}},
        {"source_digest": TEXT, "patch_id": TEXT, "hypothesis": TEXT, "suite_id": TEXT,
         "budget": BUDGET, "gates": OBJECT, "worlds": {**array(TEXT), "uniqueItems": True},
         "seeds": {**array(UINT), "uniqueItems": True},
         "counterexamples": array(TEXT)},
        {"research_plan_id": TEXT, "affected_tests": LIST, "modules": LIST,
         "required_suites": LIST, "module_impact": OBJECT, "candidate_steering_policy": OBJECT}, writes=True),
    "game.research.build": command(
        "在獨立工作樹建置已授權來源，保存日誌與候選清單。npc_clearance 的 steering_policy "
        "列出同建置策略摘要 digest、靜態庫摘要 binary_sha256 及登錄檔。", {}, {},
        {"build_id": TEXT, "source_digest": TEXT, "sha256": TEXT, "artifacts": OBJECT,
         "network_server": TEXT, "network_client": TEXT, "steering_policy": OBJECT},
        target="research_plan", writes=True, persistent=True),
    "game.research.inspect": command(
        "查詢建置、補丁、研究計畫、驗證與通道履歷。",
        {}, {"fields": array(TEXT)}, {"manifest": OBJECT, "channels": OBJECT}),
    "game.research.analyzer.register": command(
        "登錄以連續停滯 tick 數判定卡點的分析規則。",
        {"min_ticks": 8}, {"min_ticks": POS, "ignore": array(TEXT)},
        {"analyzer_id": TEXT, "digest": TEXT}, target="analyzer", writes=True),
    "game.research.analyzer.list": command(
        "列出本分支所有版本的卡點工具與範例。", {}, {}, {"items": LIST}, target=None),
    "game.research.analyzer.run": command(
        "唯讀分析逐筆檢查點的停滯區段。",
        {"samples": [{"tick": 1, "checkpoint": "door"}, {"tick": 10, "checkpoint": "door"}]},
        {"samples": array(SAMPLE)}, {"stalls": LIST, "input_digest": TEXT}, target="analyzer")
}
