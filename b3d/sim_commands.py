"""由 CLI 探索的時間模擬操作。"""

COMMANDS = {
    "sim.run": {
        "description": "計算重力與地面反彈。file 或 config 二選一，可指定 previous 重用相容檢查點",
        "params": {"file": "examples/simulation/bounce.json", "workers": 2},
        "schema": {"config": {"type": "object"}, "previous": {"type": "string", "minLength": 1}},
        "result": ["run_id", "digest", "solver_version", "checkpoints", "reuse"],
        "writes": True,
    },
    "sim.list": {
        "description": "列出工作空間中已保存的模擬及其來源",
        "params": {},
        "result": ["items", "next_cursor"],
    },
    "sim.inspect": {
        "description": "讀取求解器、場景單位及完整輸入，指定 frame 時同時取回該幀球心座標和速度",
        "params": {"run_id": "sim_example", "frame": 73},
        "required": ["run_id"],
        "result": ["run_id", "config", "environment", "digest", "reuse", "checkpoints"],
    },
    "sim.compare": {
        "description": "比較兩次等長、同幀率模擬的球心和速度。預設逐分量絕對容差 1e-10",
        "params": {"left": "sim_before", "right": "sim_after", "tolerance": 1e-10},
        "required": ["left", "right"],
        "result": ["equal", "max_error", "tolerance", "first_difference"],
    },
    "sim.bake": {
        "description": "把模擬位置寫入 Blender 場景。預設新建球體，existing 僅替換同名物件位置動畫",
        "target": "scene",
        "params": {"run_id": "sim_example", "existing": False},
        "required": ["run_id"],
        "result": ["scene_id", "scene_revision", "revision", "artifacts", "simulation"],
        "writes": True,
        "blender": True,
    },
}
