"""M3 工具、重播及工作流的介面。"""

COMMANDS = {}


def _file(op, description, result, *, writes=False, params=None):
    filename = "workflow" if op.startswith("workflow.") else "manifest"
    COMMANDS[op] = {
        "description": description, "positional": "file",
        "params": {"file": f"examples/tools/road/{filename}.json", **(params or {})},
        "required": ["file"], "result": result, "writes": writes,
    }


def _tool(op, description, result, *, writes=False, params=None, required=None):
    COMMANDS["tool." + op] = {
        "description": description, "target": "tool", "example_target": "city.road-surface@1.2.0",
        "params": params or {}, "required": required or [], "result": result, "writes": writes,
    }


_file("tool.validate", "驗證工具清單、參數和幾何公式", ["id", "version", "digest"])
_file("tool.build", "建立可攜的規範化工具清單與摘要", ["manifest", "digest"])
_file("tool.test", "執行清單範例，交叉比對兩次生成的幾何", ["tests", "digest"])
_file("tool.register", "把工具清單註冊為工作空間內的不可變版本", ["spec", "digest", "revision"], writes=True)
_tool("create", "在新目錄建立可編輯的幾何工具清單", ["file"], writes=True,
      params={"path": "./my-tool"}, required=["path"])
_tool("inspect", "顯示指定版本的清單、相依鎖與啟用狀態", ["manifest", "lock", "active"])
_tool("install", "啟用工具及鎖定相依版本", ["spec", "revision"], writes=True)
_tool("upgrade", "切換工具版本，使用 --plan 可預覽變動", ["spec"], writes=True, params={"plan": True})
_tool("rollback", "回到指定已註冊版本", ["spec", "revision"], writes=True,
      params={"to": "1.2.0"}, required=["to"])
_tool("run", "使用鎖定工具產生網格；指定場景便發布到其新版本", ["run_id", "mesh", "lock"],
      writes=True, params={"input": {"width_m": 6, "length_m": 10}, "name": "Road", "scene": "Studio"})
COMMANDS["tool.replay"] = {
    "description": "核對原始鎖檔與網格摘要後重播不可變輸入",
    "target": "run", "example_target": "run_01", "params": {"scene": "Studio", "name": "Replay"},
    "required": [], "result": ["run_id", "mesh", "lock"], "writes": True,
}
COMMANDS["tool.search"] = {
    "description": "搜尋可重用工具與已啟用版本", "positional": "query",
    "params": {"query": "road"}, "required": [], "result": ["items"],
}
COMMANDS["tool.history"] = {
    "description": "查詢已保存的工具輸入與重播識別碼", "params": {},
    "required": [], "result": ["items"],
}
_file("workflow.inspect", "讀取宣告式網格工作流定義", ["definition"])
_file("workflow.plan", "解析工具鎖與前置關係，檢查整組權限", ["order", "packages"], params={"input": {"width_m": 6}})
_file("workflow.run", "執行工作流並檢查網格接縫，指定場景時整組提交", ["meshes", "cache_hits"],
      writes=True, params={"input": {"width_m": 6}, "scene": "Studio"})
