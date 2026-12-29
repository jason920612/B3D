"""動作由已載入的 CLI 目錄產生，面板配置不會改變操作授權。"""
from hashlib import sha256
import json

from b3d import m3cli
from b3d.game_commands_m18 import PANELS

GROUPS = {
    "project": "module editor blender edit build package release",
    "assets": "asset blender edit",
    "level": "editor render edit asset",
    "terrain": "world terrain stream",
    "procedural": "world procedural generation",
    "prefab": "asset prefab component graph editor",
    "material": "material render lighting",
    "lighting": "light lighting render ray",
    "physics": "physics collision dynamics",
    "effects": "effect effects particle simulation",
    "animation": "anim animation rig",
    "cinematic": "cinematic animation sequence camera",
    "gameplay": "play graph script input",
    "ui": "ui graph player input",
    "audio": "audio",
    "navigation": "ai nav navigation npc crowd",
    "play": "runtime input player play replay snapshot server network net session",
    "profile": "profile benchmark render runtime build package release test trial",
}


def digest(data):
    return sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def actions(panel=None):
    rows = []
    for name, spec in sorted(m3cli.COMMANDS.items()):
        if not name.startswith("game."):
            continue
        domain = name.split(".")[1]
        panels = [p for p in PANELS if domain in GROUPS[p].split()] or ["project"]
        if panel and panel not in panels:
            continue
        item = {k:v for k,v in spec.items() if k not in ("handler", "validate_request")}
        schema = m3cli.parameters(name)
        units = {field:unit for field in schema for suffix,unit in
                 (("_m","m"),("_ms","ms"),("_bytes","bytes"),("_hz","Hz"),("_kg","kg"),("_tick","tick"))
                 if field.endswith(suffix)}
        item.update(operation=name, action_id=name, panels=panels, schema=schema, units=units,
                    permission="write" if spec.get("writes") else "read",
                    undoable=name in ("game.editor.apply","game.editor.undo","game.editor.redo"),
                    preview=name.endswith((".plan",".inspect",".preview")),
                    invalidates=[spec.get("target") or domain] if spec.get("writes") else [])
        rows.append(item)
    return rows
