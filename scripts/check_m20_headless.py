"""在獨立目錄驗證 M20 伺服器、同版客戶端及兩個權威世界。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from check_m15 import Server


def dependencies(exe):
    if os.name == "nt":
        output = subprocess.check_output(["dumpbin", "/nologo", "/dependents", exe])
        imports = re.findall(rb"(?im)^\s*([\w.-]+\.dll)\s*$", output)
        allowed = {"advapi32.dll", "bcrypt.dll", "kernel32.dll", "ws2_32.dll", "psapi.dll"}
    else:
        output = subprocess.check_output(["readelf", "-d", exe])
        imports = re.findall(rb"\(NEEDED\).*?\[(.*?)\]", output)
        allowed = {"libc.so.6", "libstdc++.so.6", "libm.so.6", "libgcc_s.so.1",
                   "libcrypto.so.3", "libpthread.so.0", "libdl.so.2", "ld-linux-x86-64.so.2"}
    names = sorted(name.decode().lower() for name in imports)
    assert names and not set(names) - allowed, names
    return names


def loaded_modules(pid):
    if os.name == "nt":
        names = subprocess.check_output(["powershell.exe", "-NoProfile", "-Command",
                                         f"(Get-Process -Id {int(pid)}).Modules.ModuleName"],
                                        text=True).splitlines()
    else:
        maps = Path(f"/proc/{pid}/maps").read_text().splitlines()
        names = [Path(line.split()[-1]).name for line in maps if ".so" in line]
    forbidden = ("user32.", "gdi32", "d3d", "dxgi.", "vulkan", "winmm.", "xaudio", "opengl32.",
                 "libx11.", "libwayland", "libsdl", "libasound.", "libpulse", "libvulkan.", "libgl.")
    assert names and not any(name.lower().startswith(forbidden) for name in names), names
    return sorted(set(names))


def check(server, client):
    call = server.call
    default = call("start")["handshake"]
    worlds = ["island"]
    try:
        call("start", ["control"], dynamic_bodies=2, enable_npc=True, dock_enabled=True)
        worlds.append("control")
        mismatch = client.call("join", role="player", caller="eve", player_id="eve",
                               handshake={"simulation_digest": "mismatch"}, error="REVISION_CONFLICT")
        assert "simulation_digest" in mismatch["differences"]
        assert call("inspect")["active_players"] == 0
        join = client.call("join", role="player", caller="alice", player_id="alice")
        assert join["ready"] and join["handshake"] == default
        for tick, (action, value) in enumerate([("interact", True), ("interact", True),
                                               ("ui", "accept")], start=1):
            ack = client.call("game.input.submit", caller="alice", player_id="alice",
                              authority_epoch=join["authority_epoch"], connection_id=join["connection_id"],
                              target_tick=tick, input_seq=tick, actions=[{"action": action, "value": value}])
            assert ack["status"] == "queued"
            call("step", ticks=1)
        island, control = call("inspect", worlds)
        assert island["tick"] == 3 and island["state"]["key_owner"] == "alice"
        assert any(e["type"] == "quest.changed" and e["result"] == "accepted" for e in island["events"]), island
        assert control["tick"] == 0 and not control["state"]["players"] and not control["state"]["key_owner"]
        before = control["state"]["bodies"]["buoy-0"]["position_m"]
        call("step", ["control"], ticks=4)
        unchanged, updated = call("inspect", worlds)
        assert unchanged["state"] == island["state"]
        state = updated["state"]
        assert state["bodies"]["buoy-0"]["position_m"] != before
        assert "harbor_guard" in state["npcs"] and state["effects"]["tick"] == 4
        return {"handshake": default, "loaded": loaded_modules(server.pid),
                "mismatch": "REVISION_CONFLICT", "ticks": [island["tick"], updated["tick"]],
                "quest": "accepted", "npc": sorted(state["npcs"]), "bodies": sorted(state["bodies"]),
                "effects_tick": state["effects"]["tick"]}
    finally:
        call("stop", worlds)


def check_city(server, client):
    operation = "game.crowd.simulate"
    def operations(tool):
        return json.loads(subprocess.check_output([tool.command[0], "--schema"]))["operations"]
    assert operations(server)[operation]["transport"] == "local"
    assert operation not in operations(client)
    targets = ["coast-a", "coast-b"]
    params = dict(ticks=13, workers=2, seed=42)
    client.call(operation, targets, error="INVALID_ARGUMENT", **params)
    cities = server.call(operation, targets, **params)
    assert [item["instance_id"] for item in cities] == targets
    for index, item in enumerate(cities):
        assert item["tick"] == 13 and item["seed"] == 42 + index
        assert item["population"] == [100, 900, 9000]
        assert item["updated"] == [500, 1800, 9000] and item["moves"] == 13000
        assert item["quest"] == "accepted", item
    return cities


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="建置目錄或包含 server 和 player 的解壓目錄")
    parser.add_argument("--handshake", type=Path, help="另存預設世界的實際六欄交握")
    parser.add_argument("--city", action="store_true", help="驗證本機雙城模擬及客戶端拒絕")
    args = parser.parse_args()
    if not __debug__:
        parser.error("需要啟用 Python 斷言")
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "PULSE_SERVER"):
        os.environ.pop(key, None)
    suffix = ".exe" if os.name == "nt" else ""
    with tempfile.TemporaryDirectory(prefix="b3d-headless-") as tmp:
        root = Path(tmp)
        exe = root / ("b3d-server" + suffix)
        peer = root / ("b3d-client" + suffix)
        for role, path in (("server", exe), ("player", peer)):
            folder = args.build / role
            shutil.copy2((folder if folder.is_dir() else args.build) / path.name, path)
        imports = dependencies(exe)
        server, client = Server(exe, root), Server(peer, root)
        result = check(server, client)
        if args.city:
            result["cities"] = check_city(server, client)
            if os.name != "nt":
                elapsed = server.records[-1]["response"]["result"]["quest_lod_cpu_ns"]
                assert elapsed > 0
                result["quest_lod_cpu_ns"] = elapsed
        result.update(imports=imports, server_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                      client_sha256=hashlib.sha256(peer.read_bytes()).hexdigest())
        if args.handshake:
            args.handshake.write_text(json.dumps(result["handshake"], indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
