"""海島音訊來源、預覽、離線渲染與個別實例監聽。"""
from .game_commands import FLAG, POS, TEXT, UINT, native_operation, record

OBJ = {"type": "object"}
TRACK = {"type": "array", "items": OBJ, "maxItems": 4096}
GAIN = {"type": "number", "minimum": -120, "maximum": 24}
BUS = record({"to": {"type": "string"}, "gain_db": GAIN, "mute": FLAG, "solo": FLAG})
LOOP = record({"begin": UINT, "end": POS}, ("begin", "end"))
SNAPSHOT = record({
    "id": {**TEXT, "maxLength": 128},
    "priority": {"type": "integer", "minimum": -32768, "maximum": 32767},
    "transition_frames": {**UINT, "maximum": 480000},
    "buses": {"type": "object", "additionalProperties": BUS, "description": "依匯流排 ID 覆寫原始路由與推桿"},
    "loops": {"type": "object", "additionalProperties": LOOP, "description": "依循環音效 ID 指定樣本區間，右端不含"},
}, ("id",))
SNAPSHOTS = {"type": "array", "maxItems": 128,
             "items": record({"tick": UINT, "snapshot": SNAPSHOT}, ("tick", "snapshot"))}
RENDER = {
    "revision": TEXT, "start_tick": UINT, "end_tick": {**POS, "maximum": 3600},
    "events": TRACK, "listeners": TRACK, "block_frames": {**POS, "minimum": 16, "maximum": 8192},
    "snapshots": SNAPSHOTS,
    "voice_budget": {**POS, "maximum": 128}, "gain_db": GAIN,
}
EXAMPLE = {"start_tick": 0, "end_tick": 10, "events": [
    {"tick": 1, "event_id": "e1", "cue_id": "pulse", "position_m": [0, 1, 0]}]}


def command(description, fields, params=None, required=(), *, instance=False, writes=False):
    return native_operation(description, fields, params, required, target="instance" if instance else "asset",
                            example_target="run-a" if instance else "harbor", multi=True, writes=writes,
                            persistent=writes, result={"items": {"type": "array", "items": OBJ}})


COMMANDS = {
    "game.audio.read": command("讀取音訊來源、路由與 PCM 波形摘要。", {"revision": TEXT}),
    "game.audio.plan": command("以合併補丁規劃來源變更並驗證混音圖。",
                               {"changes": OBJ}, {"changes": {"buses": {"effects": {"gain_db": -3}}}},
                               ("changes",), writes=True),
    "game.audio.apply": command("核對來源版本並發布已驗證音訊圖。",
                                {"plan_id": TEXT}, {"plan_id": "plan-a"}, ("plan_id",), writes=True),
    "game.audio.preview": command("預聽來源或候選，取得電平與 PCM 摘要。",
                                  {**RENDER, "plan_id": TEXT, "write_wav": FLAG}, EXAMPLE, writes=True),
    "game.audio.render": command("以指定事件和聽者軌跡輸出隔離雙聲道 WAV。", RENDER, EXAMPLE, writes=True),
    "game.audio.mix": command("按步排定指定實例的聲道預算、音量、靜音及路由與循環快照。",
                              {k: RENDER[k] for k in ("gain_db", "voice_budget")} |
                              {"mute": FLAG, "target_tick": POS, "snapshot": SNAPSHOT},
                              {"gain_db": -6, "snapshot": {"id": "harbor", "transition_frames": 960,
                                                         "buses": {"world": {"to": "effects"}},
                                                         "loops": {"wind": {"begin": 80, "end": 9600}}}},
                              instance=True, writes=True),
    "game.audio.inspect": command("讀取指定實例的最近混音器狀態與監聽偏好。", {}, instance=True),
}
