"""M19 的固定試玩與候選資格。"""
from .game_commands import TEXT, UINT, POS, WORKERS, FLAG, record, native_operation


def execute(root, request):
    from . import m19trial, m19validation
    op = request["operation"].rsplit(".", 1)[1]
    handler = m19trial if ".trial." in request["operation"] else m19validation
    return getattr(handler, op)(root, request)


ITEMS = {"items": {"type": "array", "items": {"type": "object"}}}
SEEDS = {"type": "array", "minItems": 1, "items": UINT, "uniqueItems": True}
BUDGET = record({"max_instances": WORKERS, "max_ticks_per_case": POS, "max_wall_seconds": POS,
                 "cpu_slots": WORKERS, "memory_bytes": POS, "storage_bytes": POS, "page_size": POS},
                ("max_instances", "max_ticks_per_case", "max_wall_seconds"))
CHANNEL = {"enum": ["preview", "stable"]}


def command(title, target, schema, example, *, required=None, result=ITEMS, multi=False, writes=True,
            persistent=False):
    return native_operation(title, schema, example, tuple(example) if required is None else required,
                            target=target, runtime="python", handler=execute, writes=writes, result=result,
                            multi=multi, persistent=persistent, base_revision="forbidden")


COMMANDS = {
    "game.trial.plan": command(
        "固定多世界與種子、建置、策略及整批預算。", "world",
        {"suite_id": TEXT, "policy_id": TEXT, "seeds": SEEDS, "budget": BUDGET, "channel": CHANNEL},
        {"suite_id": "lighthouse_route_v1", "policy_id": "driver_rules_v1", "seeds": [7, 11, 19],
         "budget": {"max_instances": 2, "max_ticks_per_case": 36000, "max_wall_seconds": 2400}},
        multi=True),
    "game.trial.run": command(
        "依完整計畫集合派工，保留每次嘗試並只發布一次。", "trial_plan", {}, {}, multi=True, persistent=True),
    "game.trial.inspect": command(
        "按頁或欄位讀取試玩案例與覆蓋分母。", "trial",
        {"fields": {"type": "array", "items": TEXT}, "cursor": UINT, "limit": POS}, {}, multi=True, writes=False),
    "game.trial.compare": command(
        "配對同世界、種子及設定的案例並定位第一筆觀察差異。", "trial",
        {"candidate_trial_id": TEXT}, {"candidate_trial_id": "trial-b"}, writes=False),
    "game.trial.revoke": command(
        "撤銷尚未發布的單次嘗試，保留原始嘗試並重派。", "trial",
        {"attempt_id": TEXT}, {"attempt_id": "attempt-a"}, result={"revoked": FLAG}),
    "game.research.validate": command(
        "固定原建置與候選，逐項驗證功能與成對效能。", "build",
        {"research_plan_id": TEXT}, {"research_plan_id": "research-a"}, persistent=True,
        result={"validation_id": TEXT, "eligible": FLAG, "verdict": TEXT, "gates": {"type": "object"}}),
    "game.research.promote": command(
        "交易核對驗證與目前通道，只切換新試玩。", "build",
        {"channel": CHANNEL, "expected": TEXT, "validation_id": TEXT},
        {"channel": "preview", "expected": "baseline", "validation_id": "validation-a"},
        result={"previous": TEXT, "build_id": TEXT, "channel": TEXT}),
    "game.research.rollback": command(
        "重新檢查歷史產物，回退後保留既有試玩。", "build",
        {"channel": CHANNEL, "expected": TEXT}, {"channel": "preview", "expected": "build-b"},
        result={"previous": TEXT, "build_id": TEXT, "channel": TEXT}),
}
