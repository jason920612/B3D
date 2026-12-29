"""本機引擎探索與外接版本管理。"""
COMMANDS = {
    "engine.discover": {
        "description": "探測內建、環境、系統與指定目錄下的 Blender 執行檔",
        "params": {}, "schema": {"path": {"type": "string"}},
        "result": ["items", "selected"], "writes": False,
    },
    "engine.register": {
        "description": "在工作空間登錄受信任的 Blender 執行檔、目錄或原生建置 manifest.json",
        "params": {"path": "./blender/blender.exe"}, "required": ["path"],
        "result": ["build_id", "path", "version", "profile"], "writes": True,
    },
    "engine.doctor": {
        "description": "診斷目前通道或指定建置的路徑、版本與執行檔完整性",
        "params": {"engine": "stable"}, "result": ["available", "issues", "actions"],
        "writes": False,
    },
}
for _command in COMMANDS.values():
    _command["base_revision"] = "forbidden"
