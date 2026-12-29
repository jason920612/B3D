"""從外部程序驗證 M15 本機伺服器。所有狀態均寫入隔離目錄。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import tempfile
import time
import uuid


class Server:
    def __init__(self, exe, root):
        self.command = [str(exe), "--root", str(root), "--request"]
        self.records = []
        self.root = root
        self.pid = None

    def call(self, verb, targets=("island",), *, error=None, key=None, **parameters):
        request = {"protocol": "1.0", "request_id": str(uuid.uuid4()), "parameters": parameters,
                   "targets": list(targets), "operation": verb if "." in verb else "game.net." + verb}
        if key:
            request["options"] = {"idempotency_key": key}
        with subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, encoding="utf-8") as child:
            stdout, stderr = child.communicate(json.dumps(request) + "\n", timeout=45)
            if not stdout:
                raise AssertionError((verb, child.returncode, stderr))
            reply = json.loads(stdout)
            self.records.append({"client_pid": child.pid, "request": request, "response": reply})
        if error:
            assert not reply["success"] and reply["error"]["code"] == error, reply
            return reply["error"]["details"]
        assert reply["success"], (verb, reply)
        result = reply["result"]
        if "server_pid" in result:
            self.pid = None if result["shutdown"] else result["server_pid"]
        return result["items"][0] if len(targets) == 1 else result["items"]

    def interrupt(self):
        # 僅中斷測試所建立、持有同一暫存工作區之伺服器。
        record = self.root / "network" / "endpoint.json"
        assert self.pid and self.pid == json.loads(record.read_text(encoding="utf-8"))["pid"]
        os.kill(self.pid, getattr(signal, "SIGKILL", signal.SIGTERM))
        self.pid = None
        time.sleep(0.3)


def check_server(server):
    call = server.call
    islands = ("island", "control")
    worlds = (*islands, "coast")
    starts = call("start", islands, profile="island", seed=7, listen="127.0.0.1:0")
    assert starts[0]["authority_epoch"] == starts[1]["authority_epoch"]
    call("start", ["coast"], profile="coast", seed=7)
    call("start", error="REVISION_CONFLICT")
    first = call("join", role="player", player_id="alice", caller="alice")
    second = call("join", role="player", player_id="bob", caller="bob", auto_ack=False)
    diff = call("join", error="REVISION_CONFLICT", role="player", player_id="eve",
                handshake={"simulation_digest": "different_collision"})
    assert "simulation_digest" in diff["differences"] and call("inspect")["active_players"] == 2
    assert first["ready"] and "baseline_id" in second["packet"]
    spectator = call("join", caller="camera", role="spectator")
    assert "inventory" not in json.dumps(spectator["packet"])
    action = [{"action": "interact", "value": True}]

    def peer(item, name):
        return {"caller": name, "connection_id": item["connection_id"],
                "authority_epoch": item["authority_epoch"]}

    def submit(item, name, **kwargs):
        return call("game.input.submit", **{**peer(item, name), "player_id": name, "input_seq": 1,
                                            "target_tick": 1, "actions": action, **kwargs})

    submit(spectator, "camera", error="PERMISSION_DENIED")
    submit(second, "bob", error="PERMISSION_DENIED")
    assert call("inspect", **peer(second, "bob"), ack_baseline=second["packet"]["baseline_id"])["ready"]
    assert submit(second, "bob")["status"] == "queued"
    assert submit(first, "alice") == submit(first, "alice")
    submit(first, "alice", actions=[], error="IDEMPOTENCY_CONFLICT")
    call("step", ticks=1)
    assert submit(first, "alice")["status"] == "applied"
    result = call("inspect")
    verdicts = [e for e in result["events"] if e.get("target") == "lighthouse_key"]
    assert len(verdicts) == 2 and sum(e["result"] == "success" for e in verdicts) == 1, result
    assert result["state"]["key_owner"] == "alice"
    assert "inventory" not in json.dumps(call("inspect", **peer(spectator, "camera"), resync=True))
    for item, name in [(first, "alice"), (second, "bob")]:
        assert call("inspect", **peer(item, name))["closed_seq"] == 1
    call("leave", **peer(first, "alice"))
    again = call("join", role="player", player_id="alice", caller="alice")
    assert again["closed_seq"] == 1 and again["connection_id"] != first["connection_id"]
    submit(first, "alice", error="PERMISSION_DENIED")
    assert submit(again, "alice")["status"] == "applied"
    move = {"player_id": "alice", "destination_instance_id": "coast", "key": "move-1"}
    prepared = call("transfer", phase="prepare", **move)
    assert prepared["status"] == "prepared"
    submit(again, "alice", error="PERMISSION_DENIED")
    server.interrupt()
    call("start", worlds)
    assert call("inspect", transfer_id=prepared["transfer_id"])["transfer"]["status"] == "prepared"
    committed = call("transfer", **move)
    assert committed["status"] == "committed"
    server.interrupt()
    call("start", worlds)
    assert call("transfer", **move)["transfer_id"] == prepared["transfer_id"]
    submit(again, "alice", error="REVISION_CONFLICT")
    assert call("step", ["control"], ticks=5)["tick"] == 5
    source, control, destination = call("inspect", worlds)
    assert not source["state"]["key_owner"] and "alice" not in source["state"]["players"]
    assert not control["state"]["key_owner"] and control["tick"] == 5
    assert destination["state"]["key_owner"] == "alice" and "alice" in destination["state"]["players"]
    assert call("join", ["coast"], role="player", caller="alice", player_id="alice")["ready"]
    assert all(row["checkpoint"] for row in call("stop", worlds))
    return {"A01": "local_processes", "A02": "passed", "A05": "passed"}


def run(exe, out, scenarios):
    with tempfile.TemporaryDirectory(prefix="b3d-net-") as tmp:
        server = Server(exe, Path(tmp))
        results = {}
        report = {"executable_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
                  "platform": platform.platform(), "results": results, "requests": server.records}
        if os.name == "nt" and shutil.which("dumpbin"):
            deps = subprocess.check_output(["dumpbin", "/nologo", "/dependents", str(exe)])
            report["imports"] = [line.strip() for line in deps.decode("ascii", "replace").splitlines()
                                 if line.lower().strip().endswith(".dll")]
        elif platform.system() == "Linux" and shutil.which("readelf"):
            deps = subprocess.check_output(["readelf", "-d", str(exe)], text=True)
            report["imports"] = [line.strip() for line in deps.splitlines() if "(NEEDED)" in line]
        try:
            results.update(check_server(server))
            for name in scenarios:
                run = server.call("test", scenario=name, seed=7)
                assert run["passed"], run
                replay = server.call("replay", artifact_id=run["artifact_id"])
                assert replay["passed"] and not replay.get("first_divergence"), replay
                results[name] = "passed"
                if out:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    src = Path(tmp) / "network" / "recordings" / (run["artifact_id"] + ".json")
                    out.with_name(out.stem + "-" + name + ".json").write_bytes(src.read_bytes())
        finally:
            if server.pid:
                server.interrupt()
            if out:
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--server", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--scenarios", nargs="*", default=[], choices=["A03", "A04"])
    args = parser.parse_args()
    run(args.server.resolve(), args.out, args.scenarios)
