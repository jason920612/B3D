"""開放世界分區、分支、串流和環境。"""
from .game_commands import FLAG, POS, TEXT, UINT, WORKERS, native_operation

OBJ = {"type": "object"}
ARR = {"type": "array"}
KEYS = {"type": "array", "items": TEXT, "uniqueItems": True}
REGION = {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}
WORLD = dict(target="world", example_target="island.relight", multi=True)
INSTANCE = dict(target="instance", multi=True, writes=True)
MERGE = {"source_branch": TEXT, "ancestor_revision": TEXT, "mode": {"enum": ["plan", "commit"]},
         "plan_id": TEXT, "workers": WORKERS}

COMMANDS = {
    "game.world.plan": native_operation(
        "從固定版本預建世界分區，列出相依格、成本、覆寫衝突與待補區域。",
        {"graph_ref": TEXT, "cells": KEYS, "region": REGION, "layers": KEYS, "parameters": OBJ,
         "overrides": OBJ, "legacy": OBJ, "fork_revision": TEXT, "workers": WORKERS,
         "reverse": FLAG, "asset_lock": OBJ, "publish_cells": KEYS},
        {"graph_ref": "island.relight", "cells": ["0,0", "1,0", "2,0"], "layers": ["simulation", "visual"]},
        **WORLD, writes=True, persistent=True, result={"plan_id": TEXT, "conflicts": ARR, "items": ARR}),
    "game.world.build": native_operation(
        "核對計畫、目標和來源頭，原子發布每個世界的固定分區清單。",
        {"plan_id": TEXT}, {"plan_id": "replace-with-plan-id"}, ("plan_id",),
        **WORLD, writes=True, persistent=True, result={"revision": TEXT, "items": ARR, "missing_cells": ARR}),
    "game.world.merge": native_operation(
        "從共同祖先合併來源，提交前須以 plan_id 重驗兩端。",
        MERGE, {"source_branch": "harbor", "ancestor_revision": "replace-with-revision", "mode": "plan"},
        ("source_branch", "ancestor_revision", "mode"), **WORLD, writes=True, persistent=True,
        result={"plan_id": TEXT, "revision": TEXT, "items": ARR, "conflicts": ARR}),
    "game.world.inspect": native_operation(
        "分頁檢視固定分區、來源和相對座標，residency 指定以實例為目標查詢駐留。",
        {"revision": TEXT, "cells": KEYS, "layers": KEYS, "region": REGION, "residency": FLAG,
         "page_size": {**POS, "maximum": 256}, "after": TEXT, "positions": ARR, "origin": OBJ, "log_id": TEXT,
         "summary": FLAG}, {"cells": ["1,0"]}, **WORLD, result={"revision": TEXT, "items": ARR, "cells": ARR}),
    "game.world.stream": native_operation(
        "提交實例的串流來源、預算和步進。budget.read_timeout_ms 可限制本次讀取時段，逾時可查缺格、重試位置及遲到回覆。",
        {"sources": ARR, "budget": OBJ, "tick": UINT, "revision": TEXT, "query": OBJ, "bodies": ARR,
         "references": OBJ, "dynamic": OBJ, "route": OBJ, "replay": ARR},
        {"sources": [], "budget": {}, "tick": 1}, ("tick",), **INSTANCE, result={"items": ARR, "tick": UINT}),
    "game.world.sample": native_operation(
        "依實例時間和分區取樣天氣、地形、水體、交通和生態，保留事件帳本。",
        {"tick": UINT, "positions": ARR, "fields": KEYS, "environment": OBJ,
         "events": ARR, "near_cells": KEYS, "revision": TEXT},
        {"tick": 0, "positions": [[300, 32, 0]], "fields": ["climate"]}, ("tick", "positions"),
        **INSTANCE, result={"items": ARR, "samples": ARR, "ledger": OBJ}),
}
