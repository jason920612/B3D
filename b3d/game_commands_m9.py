"""原生碰撞、角色、車輛操作。"""
from .game_commands import FLAG, TEXT, UINT, native_operation


def array(item):
    return {"type": "array", "items": item}


NUMBER = {"type": "number"}
V3 = {**array(NUMBER), "minItems": 3, "maxItems": 3}
V2 = {**array(NUMBER), "minItems": 2, "maxItems": 2}
ROWS = array({"type": "object"})
CONTROL = {
    "source": TEXT, "sequence": UINT, "entity_id": TEXT, "tick": UINT,
    "kind": {"type": "string", "enum": ["character", "vehicle", "impulse", "force", "kinematic"]},
    "duration_ticks": UINT, "move": V2, "look": V2, "jump": FLAG, "root_delta": V3,
    "drive": NUMBER, "steer": NUMBER, "brake": NUMBER, "point_m": V3, "force_n": V3,
    "impulse_ns": V3, "vector": V3, "velocity_mps": V3, "angular_velocity_radps": V3,
}


def operation(summary, schema, params, *, writes=False, required=()):
    return native_operation(summary, schema=schema, params=params, required=required, target="instance",
                            example_target="run-p", multi=True, writes=writes, persistent=writes,
                            result={"items": ROWS})


COMMANDS = {
    "game.physics.configure": operation(
        "建立固定步長的碰撞實例，或從 restore_from 指定實例的歷史步建立副本。backend 可選 sweep、reference 或逐島聯解的 block。獨立箱體可用 orientation_xyzw 單位四元數代替 yaw_rad，支援三軸角速度與 box3d 連續碰撞。",
        {"bodies": array({"type": "object", "properties": {
             "orientation_xyzw": {**array(NUMBER), "minItems": 4, "maxItems": 4},
             "yaw_rad": NUMBER, "angular_velocity_radps": V3, "inertia_kg_m2": V3},
             "additionalProperties": True}), "joints": ROWS, "partitions": ROWS, "material_pairs": ROWS,
         "channels": {"type": "object"}, "profile": TEXT, "backend": TEXT, "gravity_mps2": V3,
         "iterations": UINT, "substeps": UINT, "budget": UINT, "seed": UINT,
         "require_ccd": array(TEXT), "bounce_threshold_mps": NUMBER,
         "tick": UINT, "restore_from": TEXT, "override_conflict": FLAG},
        {"bodies": [{"entity_id": "floor", "position_m": [0, 0, -0.5],
                     "shape": {"kind": "box", "half_m": [10, 10, 0.5]}},
                    {"entity_id": "actor", "position_m": [0, 0, 0.9], "controller": "character"}]},
        writes=True),
    "game.physics.intent": operation(
        "按來源與序號提交輸入。ticks 為零只排程，預設推進一個固定步。",
        {**CONTROL, "intents": ROWS, "ticks": UINT, "expected_tick": UINT, "trace": FLAG},
        {"expected_tick": 0, "ticks": 60, "intents": [{"source": "player", "sequence": 1,
            "entity_id": "actor", "kind": "character", "move": [1, 0], "duration_ticks": 60}]},
        writes=True),
    "game.physics.query": operation(
        "在已提交的物理快照批次查詢射線、掃掠或重疊。箱體 sweep 可指定 rotation_axis_world 與 angle_rad。",
        {"tick": UINT, "channel": TEXT, "queries": array({"type": "object", "properties": {
            "rotation_axis_world": V3, "angle_rad": NUMBER, "duration_s": NUMBER,
            "orientation_xyzw": {**array(NUMBER), "minItems": 4, "maxItems": 4},
            "yaw_rad": NUMBER, "delta_m": V3, "origin_m": V3}, "additionalProperties": True}),
         "exclude": array(TEXT)},
        {"tick": 60, "channel": "collision", "exclude": [], "queries": [{"query_id": "floor",
            "kind": "ray", "mode": "closest", "origin_m": [0, 0, 2], "direction": [0, 0, -1],
            "t_min_m": 0, "t_max_m": 4}]}, required=("queries",)),
    "game.physics.inspect": operation(
        "查詢單步或閉區間內的姿態、支撐、接觸、事件與能量收支。",
        {"tick": UINT, "start_tick": UINT, "end_tick": UINT, "fields": array(TEXT), "entity_id": TEXT},
        {"tick": 60, "fields": ["bodies", "events", "energy"]}),
}
