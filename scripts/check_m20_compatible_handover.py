"""Exercise two different authority executables using the released portable controller."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from check_m15 import Server
from check_m20_handover import ROOT, SYSTEM, release, controller_info, controller_options

sys.path.insert(0, str(ROOT))
from b3d.m20_stage import stage


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exercise(controller, index, pin, temp):
    old = release("17b4d51a")
    base = Path(old["index"])
    contract = old["handshake"]
    assert sha(index) == pin
    candidate = json.loads(index.read_bytes())
    assert candidate["compatibility"]["network"] == contract
    assert candidate["release_id"] != old["release_id"]
    row, = [p for p in json.loads(base.read_bytes())["packages"]
            if p["product"] == "player" and p["platform"] == SYSTEM]
    stage(base, old["index_sha256"], row, base.parent / row["filename"], temp / "player")
    client = temp / "player" / ("b3d-client.exe" if os.name == "nt" else "b3d-client")
    service = temp / "shared-service"
    result = {**controller_info(controller, temp), "platform": SYSTEM, "handshake": contract,
              "client_sha256": sha(client), "source_release_id": old["release_id"],
              "destination_release_id": candidate["release_id"], "source_pin": old["index_sha256"],
              "destination_pin": pin, "commands": [], "native_sessions": [], "diagnostics": []}
    bundle = ROOT / "dist/B3D-M20-handover-17b4d51a/manifest.json"
    entry, = [row for name, row in json.loads(bundle.read_bytes())["products"].items() if SYSTEM in name]
    assert entry["executable_sha256"] == result["controller_sha256"]

    def call(*args, request=None, error=None):
        command = [str(controller), "--root", str(service), *args]
        proc = subprocess.run(command, timeout=40, capture_output=True,
                              input=json.dumps(request).encode(), **controller_options(True, temp))
        reply = json.loads(proc.stdout)
        result["commands"].append({"command": command, "request": request, "response": reply,
                                   "returncode": proc.returncode})
        if error:
            assert not reply["success"] and proc.returncode and reply["error"]["code"] == error, reply
            return
        assert reply["success"] and proc.returncode == 0, reply
        return reply["result"]

    def managed(verb, targets, parameters, error=None):
        return call("request", request={"protocol": "1.0", "request_id": f"test-{len(result['commands'])}",
                    "targets": targets, "operation": "game.net." + verb, "parameters": parameters}, error=error)

    def current():
        return json.loads((service / "service.json").read_bytes())["current"]

    def connect(tick):
        package = current()
        peer = Server(client, Path(package["data"]))
        joined = peer.call("join", role="player", caller="alice", player_id="alice")
        assert joined["ready"] and joined["handshake"] == contract
        assert joined["baseline_tick"] == joined["closed_seq"] == tick
        assert sha(Path(package["executable"])) == package["sha256"]
        result["native_sessions"].append({"release_id": package["release_id"],
                                          "server_sha256": package["sha256"], "calls": peer.records})
        return peer, {"connection_id": joined["connection_id"], "caller": "alice",
                      "authority_epoch": joined["authority_epoch"]}

    def submit(peer, session, tick, action, value):
        ack = peer.call("game.input.submit", **session, player_id="alice",
                        target_tick=tick, input_seq=tick, actions=[{"action": action, "value": value}])
        assert ack["status"] == "queued"

    def transfer(active, path, expected, tick):
        options = ["--expected-generation", str(active["generation"]),
                   "--expected-release-id", active["release_id"]]
        call("drain", *options)
        managed("join", ["island"], {"caller": "eve", "player_id": "eve", "role": "player"}, "WAIT_TIMEOUT")
        item = call("switch", *options, "--index", str(path), "--index-sha256", expected)
        assert item["generation"] == active["generation"] + 1 and item["handshake"] == contract
        assert item["ticks"] == {"island": tick, "control": 0}
        return item

    def summarize(executable, checkpoint, reject=False):
        before = sha(checkpoint)
        command = [str(executable), "--checkpoint-summary", str(checkpoint)]
        proc = subprocess.run(command, capture_output=True, timeout=10, **controller_options(True, temp))
        reply = json.loads(proc.stdout)
        assert before == sha(checkpoint)
        result["diagnostics"].append({"command": command, "sha256": before, "response": reply,
                                      "returncode": proc.returncode})
        if reject:
            assert not reply["success"] and proc.returncode == 5 and reply["error"]["code"] == "REVISION_CONFLICT"
            return
        assert reply["success"] and proc.returncode == 0
        status = reply["result"]
        items = {row["instance_id"]: row for row in status["items"]}
        assert set(items) == {"island", "control"} and items["control"]["tick"] == 0
        return status["clean_stop"], items["island"]

    first = call("start", "--index", old["index"], "--index-sha256", old["index_sha256"],
                 "--target", "island", "--target", "control")
    try:
        original = current()
        original_file = Path(original["data"]) / "network/checkpoint.json"
        peer, session = connect(0)
        submit(peer, session, 1, "interact", True)
        managed("step", ["island"], {"ticks": 1})
        submit(peer, session, 2, "interact", True)
        second = transfer(first, index, pin, 2)
        assert second["release_id"] == candidate["release_id"] and second["sha256"] != first["sha256"]
        managed("inspect", ["island"], session, "REVISION_CONFLICT")
        candidate_data = current()
        executable = Path(candidate_data["executable"])
        assert "--checkpoint-summary" in json.loads(subprocess.check_output([executable, "--schema"]))["diagnostics"]
        assert "diagnostics" not in json.loads(subprocess.check_output([original["executable"], "--schema"]))
        checkpoint = Path(candidate_data["data"]) / "network/checkpoint.json"
        original_digest = sha(original_file)
        assert original_digest == second["last_switch"]["checkpoint_sha256"]
        stopped, island = summarize(executable, original_file)
        assert stopped and island["tick"] == 2 and not island["active"] and island["connections"] == 0
        peer, session = connect(2)
        submit(peer, session, 3, "ui", "accept")
        stopped, island = summarize(executable, checkpoint)
        assert not stopped and island["queued_inputs"] == island["connections"] == 1 and island["active"]
        managed("step", ["island"], {"ticks": 1})
        before = managed("inspect", ["island", "control"], {})["items"]
        assert any(e["type"] == "quest.changed" and e["result"] == "accepted" for e in before[0]["events"])
        broken = temp / "tamper-copy.json"
        changed = json.loads(checkpoint.read_bytes())
        changed["state"]["worlds"]["island"]["tick"] += 1
        broken.write_text(json.dumps(changed), encoding="utf-8")
        summarize(executable, broken, reject=True)
        final = transfer(second, base, old["index_sha256"], 3)
        assert final["release_id"] == old["release_id"] and final["sha256"] == first["sha256"]
        assert sha(original_file) == original_digest
        stopped, island = summarize(executable, checkpoint)
        assert stopped and island["tick"] == 3 and island["queued_inputs"] == 0
        after = managed("inspect", ["island", "control"], {})["items"]
        assert [row["state"] for row in after] == [row["state"] for row in before]
        assert after[0]["state"]["key_owner"] == "alice"
        peer, session = connect(3)
        managed("step", ["island"], {"ticks": 1})
        completed = managed("inspect", ["island", "control"], {})["items"]
        assert [row["tick"] for row in completed] == [4, 0]
        peer.call("leave", **session)
        result.update(generations=[first["generation"], second["generation"], final["generation"]],
                      ticks=[second["ticks"], final["ticks"], {"island": 4, "control": 0}],
                      preserved_old_checkpoint=original_digest, quest="accepted")
    finally:
        active = call("inspect")
        if active["phase"] == "switching":
            active = call("recover")
        call("stop", "--expected-release-id", active["release_id"])
    assert not list(service.rglob("endpoint.json"))
    result["passed"] = True
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--controller", required=True, type=Path)
    parser.add_argument("--index", required=True, type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    if args.report.exists() or not __debug__:
        parser.error("Use a fresh report path and enable assertions")
    with tempfile.TemporaryDirectory(prefix="m20-compatible-") as folder:
        report = exercise(args.controller.resolve(strict=True), args.index.resolve(strict=True),
                          args.index_sha256, Path(folder).resolve())
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with args.report.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2)
    print(report["platform"], report["passed"], report["ticks"])
