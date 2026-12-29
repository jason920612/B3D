"""試玩、外部輸入及原鎖重播。"""
from . import B3DError
from .game_commands import POS, TEXT, UINT, native_operation, record
from .m19player import SUITES, execute

ACTION = record({"action": TEXT, "value": {}}, ("action", "value"))
ACTIONS = {"type": "array", "items": ACTION, "maxItems": 9}


def validate(request):
    p = request["parameters"]
    if "replay_id" in p and set(p) - {"replay_id", "replace", "recording"}:
        raise B3DError("INVALID_ARGUMENT", "重播使用原始鎖，僅可另加一筆動作替換。")
    if ("replace" in p or "recording" in p) and "replay_id" not in p:
        raise B3DError("INVALID_ARGUMENT", "匯入證據或修改動作須指定原始回放。")
    if "external_frames" in p and p.get("suite_id") == "key_contest_v1":
        raise B3DError("INVALID_ARGUMENT", "多人裁決套件固定網路事件序列。")


COMMANDS = {
    "game.trial.island": native_operation(
        "在新副本執行燈塔、依世界及種子配置門與天氣的 lighthouse_layout_v1、雨天卡點或多人道具試玩，可交付逐步玩家動作或依 replay_id 重播。",
        {"suite_id": {**TEXT, "enum": list(SUITES)}, "seed": UINT, "max_ticks": {**POS, "maximum": 36000},
         "external_frames": {"type": "array", "items": ACTIONS, "maxItems": 36000},
         "replay_id": {**TEXT, "pattern": "^island-[a-f0-9]{64}$"},
         "recording": {"type": "object", "description": "另一工作空間匯出的完整 result，須與 replay_id 相符。"},
         "replace": record({"tick": POS, "actions": ACTIONS}, ("tick", "actions"))},
        params={"suite_id": "lighthouse_route_v1", "seed": 42}, target="world", writes=True,
        handler=execute, validate_request=validate,
        result={"verdict": TEXT, "reason": TEXT, "replay_id": TEXT, "ticks": UINT,
                "events": {"type": "array", "items": TEXT}}),
}
