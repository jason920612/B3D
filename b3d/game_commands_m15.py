"""M15 本機獨立伺服器、連線與投遞錄製。"""
from .game_commands import FLAG, POS, TEXT, UINT, native_operation, record

PEER = {"caller": TEXT, "endpoint": TEXT, "authority_epoch": TEXT}
SESSION = {**PEER, "connection_id": TEXT}
PROFILE = {"profile": TEXT, "seed": UINT}
LOCK = {"network_version": TEXT, "schema_digest": TEXT, "action_digest": TEXT,
        "simulation_digest": TEXT, "physics_profile": TEXT, "tick_rate": POS}
ITEMS = {"items": {"type": "array", "items": {"type": "object"}}}


def net(description, fields, params=None, required=(), **kwargs):
    return native_operation(description, fields, params, required, target="instance", multi=True,
                            result=ITEMS, writes=True, **kwargs)


COMMANDS = {
    "game.net.start": net(
        "啟動本機獨立伺服器或從回復點重新開放實例。",
        {**PROFILE, "listen": TEXT, "world_id": TEXT, "realtime": FLAG,
         "enable_npc": FLAG, "dock_enabled": FLAG,
         "dynamic_bodies": {**UINT, "maximum": 64}, "capacity": {**POS, "maximum": 64}},
        {"listen": "127.0.0.1:0", "profile": "island"}, persistent=True),
    "game.net.join": net(
        "比對模擬版本，取得角色或觀眾連線並套用基準。",
        {**PEER, "player_id": TEXT, "role": {"enum": ["player", "spectator"]},
         "handshake": record(LOCK), "auto_ack": FLAG, "watch_grant": FLAG, "benchmark_grant": FLAG},
        {"role": "player", "player_id": "p1"}, ("role",)),
    "game.net.stream": native_operation(
        "以既有連線訂閱即時可見狀態、事件與預測修正。每個連線獨立確認基準。",
        {**SESSION, "ticks": {**POS, "maximum": 3600}, "delivery": {"enum": ["direct", "loss"]},
         "prediction": FLAG, "bias_tick": UINT},
        {"caller": "p1", "authority_epoch": "example", "connection_id": "example", "ticks": 60},
        ("caller", "authority_epoch", "connection_id", "ticks"), target="instance", result=ITEMS),
    "game.net.watch": native_operation(
        "在壓測世界持續接收並核對每三步的完整快照。",
        {**SESSION, "player_id": TEXT, "ticks": {**POS, "maximum": 27000, "multipleOf": 3}},
        {"player_id": "p1", "caller": "p1", "connection_id": "example", "ticks": 60},
        ("player_id", "caller", "connection_id", "ticks"), target="instance", result=ITEMS),
    "game.net.benchmark": native_operation(
        "在壓測世界送入限定路徑動作並核對每三步的完整快照。",
        {**SESSION, "player_id": TEXT, "ticks": {**POS, "maximum": 27000, "multipleOf": 3}},
        {"player_id": "p1", "caller": "p1", "connection_id": "example", "ticks": 60},
        ("player_id", "caller", "connection_id", "ticks"), target="instance", result=ITEMS, writes=True),
    "game.net.leave": net("中和未執行輸入並結清連線。", SESSION,
                          {"connection_id": "example"}, ("connection_id",)),
    "game.net.inspect": native_operation(
        "取得可見狀態、裁決與連線統計，指定 ack_baseline 確認套用。",
        {**SESSION, "ack_baseline": TEXT, "resync": FLAG, "after_tick": UINT, "shot_tick": UINT,
         "fields": {"type": "array", "items": TEXT}, "transfer_id": TEXT},
        target="instance", multi=True, result=ITEMS),
    "game.net.step": net("手動推進或暫停與恢復各實例。", {**PEER, "ticks": {**UINT, "maximum": 3600},
                         "paused": FLAG}, {"ticks": 1}),
    "game.net.transfer": net(
        "以同一冪等鍵準備、提交或撤銷跨實例移交。",
        {**PEER, "player_id": TEXT, "destination_instance_id": TEXT,
         "phase": {"enum": ["prepare", "commit", "abort"]}},
        {"player_id": "p1", "destination_instance_id": "coast"},
        ("player_id", "destination_instance_id"), options={"idempotency_key": TEXT}),
    "game.net.stop": net("排空指定實例並保存持久回復點。", {**PEER, "drain_ticks": UINT},
                         {"drain_ticks": 120}, persistent=True),
    "game.net.test": net("在隔離實例執行投遞或歷史物理案例。", {**PROFILE, "scenario": TEXT},
                         {"scenario": "A03", "seed": 1}, ("scenario",), persistent=True),
    "game.net.replay": net("依錄製的投遞次序重算並定位首差。", {"artifact_id": TEXT},
                           {"artifact_id": "recording"}, ("artifact_id",), persistent=True),
}
