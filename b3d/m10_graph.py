"""M10 維修圖的 CLI 契約。"""
from .game_commands import FLAG, TEXT, UINT, native_operation, record

PREVIEW = record({"tick": UINT, "seed": UINT, "interact": FLAG, "has_fuse": FLAG,
                  "pending": {"type": "object", "additionalProperties": {"type": "array", "items": UINT}}})
CHANGE = record({
    "op": {"enum": ["import", "comments", "add", "remove", "set", "move",
                     "connect", "disconnect", "reconnect"]},
    "node_id": TEXT, "edge_id": TEXT, "value": {"type": "array"},
    "position": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
    **{key: {"type": "object"} for key in ("source", "node", "edge", "parameters", "from", "to")},
}, ("op",))
GRAPH = dict(target="graph", example_target="island.repair",
             result={"items": {"type": "array", "items": {"type": "object"}}})

COMMANDS = {
    "game.graph.read": native_operation(
        "讀取來源圖、埠型別與兩份摘要，可用 preview 在隔離副本試算。",
        {"revision": TEXT, "preview": PREVIEW}, {"preview": {"has_fuse": True}}, **GRAPH),
    "game.graph.plan": native_operation(
        "依來源版本檢查節點、連線、腳本預算和維修條件。新圖使用 new 版本。",
        {"changes": {"type": "array", "items": CHANGE, "minItems": 1, "maxItems": 1024}},
        {"changes": [{"op": "set", "node_id": "repair", "parameters": {"duration_ticks": 150}}]},
        ("changes",), base_revision="required", writes=True, **GRAPH),
    "game.graph.apply": native_operation(
        "重新核對圖依賴與來源版本後發布。執行中試玩仍固定原鎖版。",
        {"plan_id": TEXT}, {"plan_id": "0" * 64}, ("plan_id",), writes=True, **GRAPH),
}
