"""M18 共用編輯器與私人工作副本。"""
from .game_commands import TEXT, UINT, POS, native_operation

PANELS = "project assets level terrain procedural prefab material lighting physics effects animation cinematic gameplay ui audio navigation play profile".split()
PANEL = {"enum": PANELS}
SURFACE = {"enum": ["standalone", "blender"]}
OBJ = {"type": "object"}
ARRAY = {"type": "array", "items": OBJ}
NAMES = {"type": "array", "items": TEXT, "uniqueItems": True}


def execute(root, request):
    from game.editor.service import execute as run
    return run(root, request)


def register(description, schema, params=None, required=(), target="editor_session", writes=True, multi=True):
    return native_operation(description, schema, params, required, target=target, writes=writes,
                            multi=bool(target and multi), runtime="python", handler=execute,
                            result={"items": ARRAY})


COMMANDS = {
    "game.editor.open": register("啟動獨立工作區或 Blender 遊戲面板",
        {"panel": PANEL, "surface": SURFACE, "blender": TEXT, "blend_file": TEXT},
        {"panel": "level", "surface": "standalone"}, ("surface","panel"), "world"),
    "game.editor.attach": register("為已運行的 Blender 工作區建立編輯階段",
        {"panel": PANEL}, {"panel": "level"}, ("panel",), "world"),
    "game.editor.layout": register("更新私人工作區版面與視圖",
        {"panel": PANEL, "layout_id": TEXT, "views": ARRAY},
        {"panel": "level"}, ("panel",)),
    "game.editor.inspect": register("查詢工作副本、草稿、檢查點及遠端差異",
        {"fields": NAMES, "offset": UINT, "limit": POS}, writes=False),
    "game.editor.checkpoint": register("保存完成的草稿、事件游標與未確認的請求",
        {"changes": ARRAY, "cursor": UINT, "pending": ARRAY, "tasks": NAMES,
         "selection": NAMES, "revision": TEXT, "expected_checkpoint": TEXT},
        {"changes": []}, ("changes",)),
    "game.editor.recover": register("在另一個工作副本重開已保存的草稿",
        {"checkpoint_id": TEXT, "surface": SURFACE, "blender": TEXT},
        {"checkpoint_id": "cp-a"}, ("checkpoint_id",), multi=False),
    "game.editor.history": register("依世界列出可復原檢查點和私人草稿摘要",
        {"offset": UINT, "limit": POS}, target="world", writes=False),
    "game.editor.parity": register("依世界與基準查核各工作區三入口實測覆蓋",
        {"panels": {"type":"array", "items": PANEL, "minItems":1, "uniqueItems":True}},
        {"panels":["level"]}, ("panels",), "world", False),
    "game.editor.actions": register("依工作區列出可呼叫動作、欄位、授權與版本摘要",
        {"panel": PANEL}, target=None, writes=False),
    "game.editor.scene": register("取得世界對應來源副本、可寫欄位與版本",
        {"scene_id": TEXT}, target="world", writes=False)
}
