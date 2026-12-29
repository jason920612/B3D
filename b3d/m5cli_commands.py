"""版本與本機診斷的 CLI 契約。"""

COMMANDS = {
    "version": {
        "description": "查詢 B3D 及協議版本，亦可用 b3d --version",
        "result_schema": {"version": {"type": "string"}, "protocol": {"type": "string"}},
        "result": ["version", "protocol"],
    },
    "doctor": {
        "description": "檢查本機執行環境與引擎。--verify 逐檔比對發行清單，結果請看 ok",
        "schema": {"verify": {"type": "boolean"}, "engine": {"type": "string"}},
        "result": ["ok", "version", "edition", "executable", "package", "python", "engine", "issues", "actions"],
        "result_schema": {
            "ok": {"type": "boolean"}, "version": {"type": "string"},
            "edition": {"type": "string"}, "executable": {"type": "string"}, "package": {"type": "object"},
            "python": {"type": "object"}, "engine": {"type": "object"},
            "issues": {"type": "array"}, "actions": {"type": "array"},
        },
    },
}
