"""使用同機的玩家包 b3d-client 驗證獨立管理器啟動的原生專服。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from check_m15 import Server
from check_m20_handover import SYSTEM, ROOT, release, controller_info, controller_options
from check_m20_headless import loaded_modules

sys.path.insert(0, str(ROOT))
from b3d.m20_stage import stage


def test(controller, temp):
    old, new = release("3fac6347"), release("17b4d51a")
    index = Path(new["index"])
    row, = [p for p in json.loads(index.read_bytes())["packages"]
            if p["product"] == "player" and p["platform"] == SYSTEM]
    stage(index, new["index_sha256"], row, index.parent / row["filename"], temp / "player")
    client = temp / "player" / ("b3d-client.exe" if os.name == "nt" else "b3d-client")
    root = temp / "service"
    report = {**controller_info(controller, temp), "client_sha256": hashlib.sha256(client.read_bytes()).hexdigest(),
              "platform": SYSTEM, "sessions": [], "commands": []}

    def call(*args, request=None):
        cmd = [str(controller), "--root", str(root), *args]
        child = subprocess.run(cmd, timeout=45, input=json.dumps(request).encode(),
                               capture_output=True, **controller_options(True, temp))
        reply = json.loads(child.stdout)
        assert child.returncode == 0 and reply["success"], reply
        report["commands"].append({"command": cmd, "request": request, "response": reply})
        return reply["result"]

    def join(tick, release_info):
        state = json.loads((root / "service.json").read_bytes())["current"]
        assert state["release_id"] == release_info["release_id"]
        data = Path(state["data"])
        pid = json.loads((data / "network/endpoint.json").read_bytes())["pid"]
        libraries = loaded_modules(pid)
        assert not any("python" in name.lower() or "_internal" in name for name in libraries)
        peer = Server(client, data)
        ready = peer.call("join", role="player", player_id="alice", caller="alice")
        assert ready["ready"] and ready["handshake"] == release_info["handshake"]
        assert ready["closed_seq"] == ready["baseline_tick"] == tick
        report["sessions"].append({"pid": pid, "release_id": state["release_id"],
                                   "server_sha256": state["sha256"], "loaded": libraries,
                                   "native_client": peer.records})
        return peer, dict(caller="alice", connection_id=ready["connection_id"],
                          authority_epoch=ready["authority_epoch"])

    call("start", "--target", "island", "--index", old["index"], "--index-sha256", old["index_sha256"])
    try:
        peer, session = join(0, old)
        ack = peer.call("game.input.submit", **session, player_id="alice", input_seq=1,
                        target_tick=1, actions=[{"action": "interact", "value": True}])
        assert ack["status"] == "queued"
        call("drain", "--expected-release-id", old["release_id"])
        result = call("switch", "--expected-release-id", old["release_id"], "--index", new["index"],
                      "--index-sha256", new["index_sha256"])
        assert result["ticks"] == {"island": 1}
        peer, next_session = join(1, new)
        assert session["authority_epoch"] != next_session["authority_epoch"]
        peer.call("leave", **next_session)
    finally:
        state = call("inspect")
        if state["phase"] == "switching":
            state = call("recover")
        call("stop", "--expected-release-id", state["release_id"])
    assert not list(root.rglob("endpoint.json"))
    report["passed"] = True
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not __debug__ or args.report.exists():
        parser.error("請啟用斷言並指定新報告路徑")
    with tempfile.TemporaryDirectory(prefix="m20-peer-") as temporary:
        evidence = test(args.controller.resolve(strict=True), Path(temporary).resolve())
    args.report.parent.mkdir(exist_ok=True, parents=True)
    with args.report.open("x", encoding="utf-8") as out:
        json.dump(evidence, out, indent=2)
    print("Native peer and checkpoint handover passed", SYSTEM)
