"""M5 工作空間副本與跨建置檢查。"""

COMMANDS = {
    "workspace.preflight": {
        "description": "檢查各現行場景的引擎鎖、缺件、節點與可能損失，不修改場景",
        "params": {"engine": "official"}, "blender": True, "base_revision": "optional",
        "result": ["revision", "target", "compatible", "items", "missing", "can_bake"],
    },
    "workspace.migrate": {
        "description": "遷移所有現行場景到新目錄，指定 --allow-bake 才可把靜態道路節點轉成網格",
        "params": {"engine": "official", "path": "./migrated"},
        "schema": {"allow_bake": {"type": "boolean"}},
        "required": ["path"], "writes": True, "blender": True,
        "result": ["revision", "target", "path", "changes", "rollback"],
    },
}
