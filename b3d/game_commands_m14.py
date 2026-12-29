"""M14 原生決策、導航、分級和群體通行。"""
from .game_commands import TEXT, POS, UINT, native_operation

OBJ = {"type": "object"}
ROWS = {"type": "array", "items": OBJ}
IDS = {"type": "array", "items": TEXT, "uniqueItems": True}
NONEMPTY = {**IDS, "minItems": 1}
PLAN = {"graph": OBJ, "blackboard": OBJ, "profile": OBJ}
BLOCKS = {"blocked_ids": IDS, "block_revision": UINT}
STEERING = {"steer_module": {**TEXT, "description": "sample.v1、cautious.v1 或建置時選配的 clearance.v1"},
            "steer_module_sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$",
                                    "description": "固定外部選速策略的來源、介面和平台摘要"},
            "blocked_passages": IDS}
ORIGIN = {"cell_id": "pier", "position_m": [1, 1, 0]}


def command(description, schema, params, *, target="instance", writes=True, task=False):
    return native_operation(description, schema, params, tuple(params), target=target,
                            multi=True, writes=writes, persistent=task, result={"items": ROWS})


COMMANDS = {
    "game.npc.compile": command("編譯具型別黑板和可續算決策樹，列出不可達節點",
        {**PLAN, "graph_ref": TEXT, "blackboard_ref": TEXT, "profile_ref": TEXT},
        {"graph_ref": "guard", "blackboard_ref": "sight", "profile_ref": "walk"},
        target="world", task=True),
    "game.npc.control": command("在已提交時間點啟停角色或變更目的地",
        {"entity_ids": NONEMPTY, "tick": UINT, "actor": OBJ, "source_id": TEXT,
         "action": {"enum": ["start", "pause", "resume", "set_goal", "stop"]},
         "goal": {"oneOf": [OBJ, {"type": "array", "items": {"type": "number"},
                                 "minItems": 3, "maxItems": 3}]}},
        {"entity_ids": ["guard"], "action": "start", "tick": 0}),
    "game.npc.inspect": command("在指定時間點查詢感知、記憶、節點、路線與物理回饋",
        {"entity_ids": NONEMPTY, "tick": UINT, "channels": NONEMPTY},
        {"entity_ids": ["guard"], "tick": 0, "channels": ["active", "position_m", "sample", "trace"]},
        writes=False),
    "game.npc.step": command("推進獨立無頭 NPC 實例到指定時間點，互動遊戲由玩法驅動",
        {**PLAN, **STEERING, "source_id": TEXT, "agents": ROWS, "tick": POS, "workers": POS,
         "targets": ROWS, "bodies": ROWS, "partitions": ROWS, "stimuli": ROWS,
         "ready_cells": IDS, "blocked_ids": IDS, "lod_input": OBJ, "seed": UINT},
        {"tick": 1}, task=True),
    "game.nav.build": command("以碰撞面、通行分類和人工覆寫發布導航分片",
        {**BLOCKS, "cell_ids": NONEMPTY, "profile_ref": TEXT, "profile": OBJ,
         "build_settings": OBJ, "world_revision": TEXT},
        {"cell_ids": ["pier"], "profile_ref": "walk", "build_settings": {"cells": [
            {"cell_id": "pier", "cell_revision": "1", "collision_digest": "pier.1",
             "surfaces": [{"id": "pier.walk", "min_m": [0, 0, 0], "max_m": [5, 5, 0]}]}]}},
        target="world", task=True),
    "game.nav.path": command("依固定分片與可用分區查詢走廊和安全前綴",
        {**BLOCKS, "source_id": TEXT, "start": OBJ, "goal": OBJ, "profile_digest": TEXT,
         "tick": UINT, "ready_cells": IDS, "goal_generation": UINT, "previous_ticket": OBJ,
         "expansion_budget": UINT, "conditions": IDS, "world_id": TEXT, "world_revision": TEXT,
         "stream_tick": UINT, "stream_source_id": TEXT, "stream_budget": OBJ},
        {"start": ORIGIN, "goal": {**ORIGIN, "position_m": [3, 3, 0]},
         "profile_digest": "walk", "tick": 0}),
    "game.crowd.simulate": command("並行模擬獨立實例，不寫入既有世界。city 為沿岸城市與燈塔任務，最多 9000 步，Windows 可選 B3D_CITY_TICK_BOOST=1。具備 world、play 與 physics 時可選島嶼種子 42。island.walk 由 M9 控制角色跨三格，blocked_instances 指定改道的實例。island.bridge 執行雙向單線橋預約，兩者最多 36000 步。island.landing 的 ticks 表示居民升降級循環數，最多 100 輪。",
        {"ticks": {**POS, "maximum": 36000}, "workers": {**POS, "maximum": 16}, "seed": UINT,
         "scenario": {"enum": ["city", "island.walk", "island.bridge", "island.landing"]},
         "blocked_instances": IDS, "restore_tick": POS, "fallen_tick": POS, "clear_tick": POS,
         "per_side": {**POS, "maximum": 20}, "steer_module": TEXT},
        {"ticks": 13}, writes=False),
    "game.crowd.configure": command("設定分級門檻、更新週期與成員資料",
        {"group_ids": NONEMPTY, "policy_digest": TEXT, "tick": UINT, "policy": OBJ, "members": ROWS},
        {"group_ids": ["coast"], "policy_digest": "coast.1", "tick": 0}),
    "game.crowd.steer": command("以完整近距離快照仲裁速度與通行權",
        {**STEERING, "tick": UINT, "agents": ROWS, "neighbor_limit": POS,
         "lease_ticks": POS, "batch_limit": POS, "stall_window": POS},
        {"tick": 1, "agents": [{"entity_id": "guard", "position_m": [0, 0, 0],
                                 "desired_mps": [1, 0, 0]}]}),
}
