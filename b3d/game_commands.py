"""原生遊戲命令宣告與 M6 操作。擴充方式見 GAME.md。"""

TEXT = {"type": "string", "minLength": 1}
UINT = {"type": "integer", "minimum": 0, "maximum": 2**64 - 1}
POS = {**UINT, "minimum": 1}
FLAG = {"type": "boolean"}
WORKERS = {**POS, "maximum": 64}
GUARDS = {"expected_tick": UINT, "expected_generation": UINT}


def record(properties, required=()):
    return {"type": "object", "properties": properties,
            "required": list(required), "additionalProperties": False}


DEMAND = record({"memory_bytes": POS, "storage_bytes": POS, "cpu_slots": POS, "weight": WORKERS})
SCHEDULER = record({
    "slots": POS, "page_size": POS, "memory_bytes": POS, "storage_bytes": POS,
    "timeout_ms": {**POS, "maximum": 4294967294},
    "cancel": {"type": "array", "items": TEXT, "uniqueItems": True},
    "demands": {"type": "object", "additionalProperties": DEMAND},
})
INPUT = record({
    "tick": POS, "source": TEXT, "target": {"type": "string", "const": "counter"},
    "sequence": UINT, "version": {"type": "integer", "const": 1},
    "add": {"type": "integer", "minimum": -(2**63), "maximum": 2**63 - 1},
}, ("tick", "source", "sequence", "add"))
TARGETS = {"world": "coast", "instance": "run-a", "snapshot": "save-a"}


def native_operation(description, schema, params=None, required=(), *, target=None, example_target=None,
                     result=None, writes=False, multi=False, persistent=False, runtime="game",
                     base_revision="optional", options=None, optional_target=False, constraints=None,
                     validate_request=None, handler=None):
    """登錄原生整批操作。persistent 令同步和非同步共用一筆任務與冪等鍵。"""
    if target and not example_target:
        example_target = TARGETS.get(target, f"{target}-a")
    outputs = dict(result or {})
    accepted = dict(options or {})
    if persistent:
        outputs.update(task_id=TEXT, status=TEXT)
        accepted.update({"idempotency_key": TEXT, "async": FLAG})
    return {
        "description": description, "schema": schema, "params": params or {}, "required": required,
        "target": target, "example_target": example_target, "multi": multi, "writes": writes,
        "base_revision": base_revision, "options": accepted, "runtime": runtime, "persistent": persistent,
        "result": list(outputs), "result_schema": outputs, "optional_target": optional_target,
        "constraints": constraints or {}, "validate_request": validate_request, "handler": handler,
    }


def operation(description, schema, params=None, required=(), *, target="instance", writes=True):
    result = {"items": {"type": "array", "items": {"type": "object"}}, "metrics": {"type": "object"},
              "task_id": TEXT, "status": TEXT}
    return {
        "description": description, "target": target, "example_target": TARGETS[target], "multi": True,
        "writes": writes, "base_revision": "optional", "params": params or {}, "required": required,
        "options": {"idempotency_key": TEXT, "async": FLAG, "atomic": {"type": "boolean", "const": False}},
        "schema": {**(GUARDS if target == "instance" else {}), **schema, "scheduler": SCHEDULER},
        "result": list(result), "result_schema": result,
    }


COMMANDS = {
    "game.runtime.create": operation(
        "從計數器世界建立獨立實例，回傳 instance_id、初始 tick 和版本鎖",
        {"fixture": {"type": "string", "const": "counter"},
         "artifact_id": {**TEXT, "description": "M8 編譯資產入口，M6 回報 CAPABILITY_UNAVAILABLE。"},
         "seed": UINT, "history_limit": POS,
         "step": record({"numerator": POS, "denominator": POS}, ("numerator", "denominator")),
         "module": {"enum": ["counter.v1", "counter.v2"]}},
        {"fixture": "counter", "seed": 7}, target="world"),
    "game.runtime.step": operation(
        "從指定 tick 推進固定步數，可附帶指定步生效的輸入，fail_tick 供回復實驗使用",
        {"ticks": POS, "workers": WORKERS, "fail_tick": POS, "inputs": {"type": "array", "items": INPUT},
         "realtime": {**FLAG, "default": False, "description": "依單調時鐘推進，以 ticks 為本次步數上限。"},
         "catchup_budget": {**POS, "default": 4, "description": "僅即時模式可用，每輪最多追趕的步數。"}},
        {"ticks": 60, "expected_tick": 0}, ("ticks", "expected_tick")),
    "game.runtime.inspect": operation(
        "讀取最新或指定步的快照、輸入、事件與資源指標",
        {"tick": UINT, "include": {"type": "array", "items": {"enum": ["state", "inputs", "events", "metrics"]},
                                   "uniqueItems": True}}, {"include": ["state", "metrics"]}, writes=False),
    "game.runtime.stop": operation("停止指定實例並保留已提交的歷史", {}),
    "game.snapshot.save": operation(
        "保留最新或指定步為固定存檔並取得 snapshot_id，interrupt 供中斷發布實驗使用",
        {"tick": UINT, "interrupt": FLAG}, {"tick": 60}),
    "game.snapshot.restore": operation("從存檔分岔為新實例，保留原時間線", {}, target="snapshot"),
    "game.replay.verify": operation(
        "從存檔重播原實例，或指定另一實例的輸入，回報首次差異",
        {"instance_id": TEXT, "end_tick": UINT, "compare_instance_id": TEXT, "workers": WORKERS,
         "mode": {"enum": ["exact", "tolerance"]}, "abs_tol": {"type": "number", "minimum": 0},
         "rel_tol": {"type": "number", "minimum": 0}},
        {"instance_id": "run-a", "end_tick": 120}, ("instance_id", "end_tick"), target="snapshot", writes=False),
    "game.module.inspect": operation("查詢遊戲模組鎖及版本相依性", {}, writes=False),
    "game.module.plan": operation(
        "檢查候選原生模組及切換條件並取得 plan_id",
        {"candidate": {"enum": ["counter.v1", "counter.v2", "counter.bad"]}},
        {"candidate": "counter.v2"}, ("candidate",)),
    "game.module.apply": operation(
        "按計畫切換模組，fail_migration 供驗證遷移失敗回退使用",
        {"plan_id": TEXT, "fail_migration": FLAG}, {"plan_id": "plan-a"}, ("plan_id",)),
}
