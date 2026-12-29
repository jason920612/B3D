"""M10 海島試玩、輸入與版本化存檔。"""
from .game_commands import FLAG, TEXT, UINT, POS, native_operation, record
from .m10_audio import COMMANDS as AUDIO
from .m10_graph import COMMANDS as GRAPH

def action(description, schema, params=None, required=(), target="instance", writes=True):
    return native_operation(description, schema, params, required, target=target, writes=writes,
                            multi=True, persistent=writes,
                            result={"items":{"type":"array","items":{"type":"object"}}})

PLAYER = {"player_id": TEXT}
MODE = {"mode":{"enum":["windowed","headless"]}, "manual":FLAG,
        "backend":{"enum":["auto","software","d3d12","vulkan"]}}
STEPS = {"ticks":{**POS,"maximum":36000},"expected_tick":UINT}
COMMANDS = {
    **AUDIO, **GRAPH,
    "game.play.start": action("從指定編譯包或內建海島開啟獨立試玩。lift_door 可指定編譯包中的門在開啟時沿世界 +Z 升起。", {
        **MODE,"manifest_digest":TEXT,"scenario_id":{"const":"island.relight","type":"string"},
        "seed":UINT,"weather":{"enum":["clear","rain"]},"sealed_door":FLAG,"blocked_exits":FLAG,
        "lift_door":{"enum":["warehouse_door","tower_door"]},
        "dock_enabled":FLAG,"npc":{"type":"object"},"stream_instance_id":TEXT,"environment":{"type":"object"}},
        {"scenario_id":"island.relight","mode":"headless","seed":42},target="world"),
    "game.play.stop": action("停止試玩並保留紀錄，來源不變。",{}),
    "game.play.entities": action("查詢試玩實體相對於父節點的位置、矩陣與來源鍵 source。island 提供內建地圖摘要與角色綁定。升降門、街屋及路段另附世界座標碰撞殼 collision。燈具另附光源定義及啟用點光的世界座標、燭光和正下方照度。",{
        "entity_ids":{"type":"array","minItems":1,"maxItems":256,"items":TEXT,"uniqueItems":True},
        "expected_tick":UINT},{"entity_ids":["tower_door"]},("entity_ids",),writes=False),
    "game.play.update": action("在指定步切換相容的編譯包。",{"manifest_digest":TEXT,"target_tick":POS},
        {"manifest_digest":"compiled-a","target_tick":60},("manifest_digest","target_tick")),
    "game.play.step": action("按已受理的玩家輸入推進固定步。",STEPS,{"ticks":1},("ticks",)),
    "game.play.run": action("由離線自主玩家試走海島並記錄逐步回放。",{**STEPS,"trace":FLAG},
        {"ticks":36000,"trace":True}),
    "game.play.save": action("保存試玩狀態與版本鎖。",{}),
    "game.play.restore": action("從固定存檔建立新試玩，撤銷先前外部控制。",MODE,target="snapshot"),
    "game.player.bind": action("綁定玩家控制來源與期限。",{
        **PLAYER,"controller":{"enum":["cli","device","bot","replay"]},"until_tick":POS,"handoff":FLAG,"schema_version":POS},
        {"player_id":"p1","controller":"cli","until_tick":36000},("player_id","controller","until_tick")),
    "game.player.observe": action("取得已提交的玩家觀測、個人輸入裁決與 UI 樹。",{
        **PLAYER,"fields":{"type":"array","items":TEXT},"input_seq":POS},{"player_id":"p1"},("player_id",),writes=False),
    "game.input.submit": action("送交指定步的完整動作快照。",{
        **PLAYER,"schema_version":POS,"input_seq":POS,"target_tick":POS,
        "connection_id":TEXT,"authority_epoch":TEXT,"endpoint":TEXT,"caller":TEXT,
        "actions":{"type":"array","items":record({"action":TEXT,"value":{}},("action","value"))}},
        {"player_id":"p1","input_seq":1,"target_tick":1,"actions":[{"action":"interact","value":True}]},
        ("player_id","input_seq","target_tick","actions")),
}


