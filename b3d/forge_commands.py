"""本機引擎開發指令。示範值與輸入契約共同供 CLI、schema、examples 使用。"""

_TEXT = {"type": "string"}
_BOOL = {"type": "boolean"}
_BUILD = "sha256:0123456789abcdef"
_BRANCH = "city-dev"
_CHANNEL = "city-stable"
_CHANGE = {"channel": _TEXT, "actor": _TEXT, "expected": _TEXT}
_JOB = {"async": _BOOL, "idempotency_key": _TEXT}

COMMANDS = {
    "engine.source": {
        "description": "查詢來源與修訂，以 --read、--diff 或 --export 檢視，--apply 需附 --base 來源摘要",
        "params": {"engine": "official"},
        "schema": {"engine": {"type": "string", "default": "official"}, "read": _TEXT,
                   "apply": _TEXT, "base": _TEXT, "diff": _BOOL, "export": _TEXT},
        "writes": True, "result": ["source_digest"],
    },
    "engine.fork": {
        "description": "從基準建立獨立的來源工作樹，可用 --path 指定本機來源",
        "params": {"from": "official", "name": _BRANCH}, "required": ["name"],
        "schema": {"path": _TEXT, "from": {"type": "string", "default": "official"}},
        "result": ["name", "source_digest"], "writes": True,
    },
    "engine.build": {
        "description": "建置候選，release 編譯 Blender 本體，extension 編譯原生擴充。--preflight 僅檢查，--async 背景執行",
        "params": {"name": _BRANCH, "profile": "release"}, "positional": "name", "required": ["name"],
        "schema": {"profile": {"enum": ["release", "extension"], "default": "release"},
                   "base": _TEXT, "jobs": {"type": "integer", "minimum": 1}, "preflight": _BOOL},
        "options": _JOB, "writes": True, "result": ["build_id", "task_id", "status"],
    },
    "engine.test": {
        "description": "驗證候選建置並保存證據，可選 smoke 或 city-node 測試，--async 背景執行",
        "params": {"build_id": _BUILD, "suite": "city-node"}, "positional": "build_id",
        "required": ["build_id"], "schema": {"suite": {"enum": ["smoke", "city-node"]}},
        "options": _JOB, "writes": True, "result": ["build_id", "task_id", "status"],
    },
    "engine.compare": {
        "description": "以相同場景對照多個建置，識別以逗號分隔或傳入陣列，可用 --async 背景執行",
        "params": {"engines": "official," + _BUILD, "scene": "Studio"}, "required": ["engines"],
        "schema": {"engines": {"type": ["string", "array"], "items": _TEXT, "minItems": 2}},
        "options": _JOB, "writes": True, "result": ["task_id", "status"],
    },
    "engine.jobs": {
        "description": "依 --limit 與 --cursor 分頁查看引擎任務，以 task get、cancel、retry 管理單一任務",
        "result": ["items", "next_cursor"],
    },
    "engine.inspect": {
        "description": "查詢指定建置的版本與驗證狀態",
        "params": {"build_id": "official"}, "positional": "build_id", "required": ["build_id"],
        "result": ["build_id"],
    },
    "engine.history": {
        "description": "追溯通道啟用及回退紀錄",
        "params": {"channel": _CHANNEL}, "result": ["items"],
    },
    "engine.promote": {
        "description": "啟用已驗證的建置，--expected 可指定預期的原建置",
        "params": {"build_id": _BUILD, "channel": _CHANNEL}, "positional": "build_id",
        "required": ["build_id"], "schema": _CHANGE, "writes": True, "result": ["build_id", "channel"],
    },
    "engine.rollback": {
        "description": "回退發行通道，不覆寫已儲存的場景或正在使用的建置",
        "params": {"channel": _CHANNEL, "to": "official"}, "schema": _CHANGE,
        "writes": True, "result": ["build_id", "channel"],
    },
}

for _entry in COMMANDS.values():
    # 工作樹與建置由來源摘要及通道 expected 進行並行檢查。
    _entry["base_revision"] = "forbidden"
