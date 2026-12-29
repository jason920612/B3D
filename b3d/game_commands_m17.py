"""M17 進階物理與裝飾效果。"""
from functools import partial
from .game_commands import TEXT, UINT, POS, FLAG, native_operation, record

_effects = partial(native_operation, target="instance", multi=True,
                   result={"items": {"type": "array", "items": {"type": "object"}}})
_num = {"type": "number"}
_xyz = {"type": "array", "items": _num, "minItems": 3, "maxItems": 3}
_contact = {"friction": {**_num, "minimum": 0},
            "restitution": {**_num, "minimum": 0, "maximum": 1}}
_wall = record({"id": TEXT, "position": _xyz,
                "half": {**_xyz, "items": {**_num, "exclusiveMinimum": 0}}, **_contact},
               ("id", "position", "half"))
_debris = record({"gravity_mps2": _xyz, **_contact,
                  "walls": {"type": "array", "items": _wall, "maxItems": 256}})
_debris["description"] = "fracture 可選。單片完全解連後以 M9 進行自由飛行，預設零重力。"
_piece = record({"fragment_id": TEXT, "impulse_ns": _xyz, "point_m": _xyz},
                ("fragment_id", "impulse_ns"))
_float = {
    "coupling": {**TEXT, "description": "one_way 為預設。liquid 的 two_way 可用固定 U 管 buoy=true，或 volume3d 的六自由度球體 body。"},
    "body": {"type": "object", "description": "volume3d 浸入球體。槽內座標，質心及角速度可跨三軸。",
             "properties": {"mass_kg": _num, "radius_m": _num, "position_m": _xyz, "velocity_m_s": _xyz,
                            "omega_rad_s": _xyz, "orientation_wxyz": {"type": "array", "items": _num,
                                                                   "minItems": 4, "maxItems": 4}}},
    "second_level_m": _num, "partition_system_id": TEXT, "source_m3": _num,
    "velocity_m_s": _xyz, "sealed": FLAG,
    "buoy": FLAG, "area_m2": _num, "height_m": _num, "level_m": _num, "density_kg_m3": _num,
    "buoy_area_m2": {**_num, "description": "雙向模型每柱截面為 area_m2 的一半。"},
    "buoy_height_m": _num, "buoy_mass_kg": _num, "buoy_z_m": _num, "buoy_v_m_s": _num,
    "origin_m": _xyz, "column_spacing_m": _num, "signal_z_m": _num,
    "bend_damping_ns_m": {**_num, "minimum": 0, "maximum": 1e8}}
_soft = {
    "model": {**TEXT, "description": "liquid 可選 volume3d，每槽 4×4×4 格。soft 可用 axial 或 tetra。tetra 使用 discrete_gradient。"},
    "solver": TEXT, "subdivisions": {**POS, "maximum": 2},
    "shear_pa": {**_num, "minimum": 10, "maximum": 1e5},
    "bulk_pa": {**_num, "minimum": 1e3, "maximum": 1e6},
    "density": _num, "side": _num, "damping": _num, "substeps": {**POS, "maximum": 64}}
_system = {"type": "object", "required": ["system_id", "type"],
           "properties": {"type": {"enum": ["fracture", "cloth", "soft", "ccd", "liquid", "hair", "particles"]},
                          "system_id": TEXT, "entity_id": TEXT, "group": TEXT,
                          "debris": _debris, **_float, **_soft}, "additionalProperties": True}
_payload = {"type": "object", "properties": {
    "force_n": _xyz, "point_m": _xyz, "rate_m3_s": _num, "duration_ticks": POS,
    "pistons": {"type": "array", "items": record({"area_m2": _num, "stroke_m": _num}, ("stroke_m",))},
    "force_z_n": {**_num, "description": "two_way 浮體 load 單步垂直力，向上為正。"},
    "work_j": _num, "point": _xyz,
    "debris_impulses": {"type": "array", "items": _piece, "maxItems": 256},
    "height": _num, "force": {"type": ["number", "array"]}, "node": UINT, "duration": POS},
    "additionalProperties": True}
_slots = {**UINT, "maximum": 64}
_trigger = {"entity_id": "gate", "system_id": "gate", "source": "player", "tick": 1,
            "sequence": 1, "kind": "load", "payload": {"point": [0, 0, 0], "work_j": 10}}
COMMANDS = {
    "game.effects.configure": _effects(
        "配置固定步進系統。dock 為木柵、帆布、護舷、浮標及粉塵組合。再次設定須帶 base_revision。",
        {"profile": {"enum": ["custom", "dock"]}, "tick": UINT,
         "systems": {"type": "array", "items": _system, "minItems": 1, "maxItems": 64},
         "backend": {"enum": ["cpu", "audit"]},
         "wind": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
         "budget": record({"particles": {**UINT, "maximum": 65536}, "authoritative": _slots,
                           "snapshot_bytes": {**POS, "maximum": 48*1024*1024}})},
        {"profile": "dock", "tick": 0}, ("tick",), writes=True),
    "game.effects.trigger": _effects(
        "以來源與序號去重，排程未來步的載荷、釋放、流量或發射。",
        {"entity_id": TEXT, "system_id": TEXT, "source": TEXT, "tick": POS, "sequence": UINT,
         "kind": {"enum": ["load", "release", "flow", "emit"]}, "payload": _payload},
        _trigger, tuple(_trigger), writes=True),
    "game.effects.step": _effects(
        "整批推進 1/60 秒固定步，全部完成才發布。trace 可回傳逐步原始資料。",
        {"steps": {**POS, "maximum": 3600}, "trace": FLAG, "authoritative": _slots,
         "positions_m": {"type": "array", "items": {"type": "array", "items": {"type": "number"},
                                                      "minItems": 3, "maxItems": 3}}},
        {"steps": 1}, ("steps",), writes=True, persistent=True),
    "game.effects.restore": _effects(
        "回到歷史步，保留已受理輸入供重播。",
        {"tick": UINT}, {"tick": 0}, ("tick",), writes=True),
    "game.effects.inspect": _effects(
        "依版本、步、群組與實體檢查已提交狀態和事件。inputs 可查受理記錄。",
        {"tick": UINT, "system_id": TEXT, "entity_id": TEXT, "group": TEXT, "revision": TEXT,
         "fields": {"type": "array", "items": TEXT}, "inputs": FLAG, "offset": UINT, "limit": _slots},
        {"system_id": "gate", "fields": ["sweeps", "shells"]}, base_revision="forbidden"),
}
