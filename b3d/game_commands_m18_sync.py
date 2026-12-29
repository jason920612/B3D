"""M18 編輯動作。各入口僅提交同一份型別化請求。"""
from .game_commands import TEXT, FLAG, native_operation, record


def execute(root, request):
    from .game_editor_sync import execute as sync
    return sync(root, request)


def command(label, field, schema, example, output):
    return native_operation(label, {field: schema}, {field: example}, (field,),
                            target="world", multi=True, writes=True, runtime="python",
                            persistent=True, base_revision="required", handler=execute,
                            options={"atomic": FLAG},
                            result={output: TEXT, "revision": TEXT,
                                    "items": {"type": "array", "items": {"type": "object"}}})


CHANGE = record({"world_id": TEXT, "scene_id": TEXT, "mount_id": TEXT,
                 "resource_id": TEXT, "field": TEXT,
                 "layer": {"enum": ["source", "override", "instance", "native_copy"]}, "value": {}},
                ("world_id", "resource_id", "field", "layer", "value"))
COMMANDS = {
    "game.editor.plan": command("依來源映射規劃編輯，保留提案與失效範圍", "changes",
                                {"type": "array", "minItems": 1, "items": CHANGE},
                                [dict(world_id="coast", resource_id="door", layer="override",
                                      field="transform.local.translation_m", value=[1.5, 0, 0])], "plan_id"),
    "game.editor.apply": command("按固定基準提交原編輯計畫", "plan_id", TEXT, "plan-a", "edit_id"),
    "game.editor.undo": command("為已提交編輯建立並提交反向提案", "edit_id", TEXT, "edit-a", "edit_id"),
    "game.editor.redo": command("以已完成撤銷的紀錄建立新提交", "edit_id", TEXT, "edit-b", "edit_id"),
}
