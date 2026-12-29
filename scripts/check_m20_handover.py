"""以三版實際 M20 專服包核對多世界排空、交接、重連及版本衝突。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "67d3b968": "91d0c72e940cf50c739692a395f331d0efc75ccbdfa43115b4f70c9135977512",
    "3fac6347": "9b551fcdab4d4aeac36a9de0048849a47f0271848c51925f173f4d366f9b1b75",
    "17b4d51a": "66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec",
}
WORLDS = ["island", "control"]
SYSTEM = "windows-x64" if os.name == "nt" else "linux-x64"


def controller_options(frozen, cwd):
    if not frozen:
        return {"cwd": ROOT}
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in {"PYTHONPATH", "PYTHONHOME"}}
    env["PYTHONNOUSERSITE"] = "1"
    return {"cwd": cwd, "env": env}


def controller_info(path, cwd):
    if path is None:
        return {"frozen": False, "controller_sha256": None,
                "controller": [sys.executable, "-B", "-m", "b3d.m20_handover"]}
    executable = path.resolve(strict=True)
    digest = hashlib.sha256(executable.read_bytes()).hexdigest()
    capabilities = json.loads(subprocess.check_output([str(executable), "capabilities"], timeout=30,
                                                       **controller_options(True, cwd)))
    assert capabilities["frozen"] is True and capabilities["platform"] == SYSTEM
    assert {"start", "switch", "recover", "request", "stop"} <= set(capabilities["commands"])
    return {"frozen": True, "controller_sha256": digest, "capabilities": capabilities,
            "controller": [str(executable)], "controller_cwd": str(cwd),
            "cleared_environment": ["PYTHONPATH", "PYTHONHOME"], "PYTHONNOUSERSITE": "1"}


def release(prefix):
    path = ROOT / "dist" / ("B3D-M20-preview-" + prefix) / "index.json"
    if prefix == "3fac6347":
        path = ROOT / ".runtime/m20/repro/packages/index.json"
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    assert digest == PINS[prefix], path
    index = json.loads(data)
    server, = [item for item in index["packages"] if item["platform"] == SYSTEM and
               item["filename"].startswith("b3d-server-")]
    assert index["release_id"].startswith(prefix)
    return {"index": str(path), "index_sha256": digest, "package_sha256": server["artifact_id"],
            "release_id": index["release_id"], "handshake": index["compatibility"]["network"]}


def check(root, report):
    incompatible, old, new = report["releases"] = [release(prefix) for prefix in PINS]
    lock = old["handshake"]
    assert incompatible["handshake"]["simulation_digest"] != lock["simulation_digest"]
    assert new["handshake"] == lock and set(lock) == {
        "network_version", "simulation_digest", "schema_digest", "action_digest", "physics_profile", "tick_rate"}
    records = report["commands"] = []

    def run(*args, request=None, error=None):
        cmd = [*report["controller"], "--root", str(root), *args]
        child = subprocess.run(cmd, capture_output=True, timeout=60,
                               **controller_options(report["frozen"], root.parent),
                               input=(json.dumps(request) + "\n").encode() if request else b"")
        if not child.stdout:
            raise RuntimeError((args, child.returncode, child.stderr[-1024:]))
        reply = json.loads(child.stdout)
        records.append({"command": cmd, "request": request, "response": reply, "returncode": child.returncode})
        if error:
            assert child.returncode != 0 and reply["success"] is False, (args, reply)
            code = reply["error"]["code"]
            assert code == error, (args, reply)
            return code
        assert child.returncode == 0 and reply["success"] is True, (args, reply)
        return reply["result"]

    def net(op, targets=("island",), error=None, **params):
        request = {"protocol": "1.0", "request_id": f"handover-{len(records)}",
                   "operation": op if "." in op else "game.net." + op,
                   "parameters": params, "targets": list(targets)}
        result = run("request", request=request, error=error)
        if error:
            return result
        by_id = {item["instance_id"]: item for item in result["items"]}
        assert len(result["items"]) == len(by_id) == len(targets)
        assert not any("error" in item for item in by_id.values()), by_id
        return by_id[targets[0]] if len(targets) == 1 else [by_id[key] for key in targets]

    def status(info, phase, release):
        assert info["phase"] == phase and info["release_id"] == release["release_id"], info
        assert sorted(info["targets"]) == sorted(WORLDS) and isinstance(info["generation"], int)
        assert info["authority_locked"] == (phase != "stopped")
        assert len(list(root.rglob("endpoint.json"))) == int(phase != "stopped")
        return info["generation"]

    expected = ["--expected-release-id", old["release_id"]]
    switch = ["switch", *expected, "--index", new["index"], "--index-sha256"]
    alice = {"role": "player", "caller": "alice", "player_id": "alice", "handshake": lock}
    eve = {**alice, "caller": "eve", "player_id": "eve"}
    mismatch = {**eve, "handshake": {**lock, "simulation_digest": "0" * 64}}
    try:
        first = run("start", "--index", old["index"], "--index-sha256", old["index_sha256"],
                    "--target", "island", "--target", "control")
        generation = status(first, "running", old)
        net("join", **mismatch, error="REVISION_CONFLICT")
        joined = net("join", **alice)
        assert joined["ready"] and joined["handshake"] == lock
        session = {"caller": "alice", "connection_id": joined["connection_id"],
                   "authority_epoch": joined["authority_epoch"]}
        for tick, (action, value) in enumerate([("interact", True), ("interact", True), ("ui", "accept")], 1):
            ack = net("game.input.submit", **session, player_id="alice", input_seq=tick, target_tick=tick,
                      actions=[{"action": action, "value": value}])
            assert ack["status"] == "queued"
            if tick == 3:
                status(run("drain", *expected), "draining", old)
                net("join", **eve, error="WAIT_TIMEOUT")
            net("step", ticks=1)
        assert net("inspect", **session)["closed_seq"] == 3
        before = net("inspect", WORLDS)
        assert [item["tick"] for item in before] == [3, 0]
        assert before[0]["state"]["key_owner"] == "alice" and before[0]["connections"] == 1
        assert any(e["type"] == "quest.changed" and e["result"] == "accepted" for e in before[0]["events"])
        assert before[1]["connections"] == 0 and not before[1]["state"]["players"]
        report["bad_pin"] = run(*switch, "0" * 64, error="PERMISSION_DENIED")
        report["incompatible"] = run("switch", *expected, "--index", incompatible["index"],
                                     "--index-sha256", incompatible["index_sha256"], error="REVISION_CONFLICT")
        status(run("inspect"), "draining", old)
        assert net("inspect", **session)["closed_seq"] == 3
        second = run(*switch, new["index_sha256"])
        assert status(second, "running", new) > generation
        assert second["ticks"] == {"island": 3, "control": 0} and second["handshake"] == lock
        switched = second["last_switch"]
        assert switched["from"] == old["release_id"] and switched["to"] == new["release_id"]
        checkpoints = [hashlib.sha256(path.read_bytes()).hexdigest() for path in root.rglob("checkpoint.json")]
        assert len(checkpoints) == 2 and switched["checkpoint_sha256"] in checkpoints
        report["checkpoint_sha256"] = switched["checkpoint_sha256"]
        after = net("inspect", WORLDS)
        for previous, current in zip(before, after):
            assert current["state"] == previous["state"] and current["tick"] == previous["tick"]
            assert current["handshake"] == lock and current["connections"] == 0
            assert current["authority_epoch"] != previous["authority_epoch"]
        report["stale_session"] = net("inspect", **session, error="REVISION_CONFLICT")
        net("join", **mismatch, error="REVISION_CONFLICT")
        peer = net("join", **alice)
        assert peer["handshake"] == lock and peer["ready"] and peer["closed_seq"] == 3
        assert peer["connection_id"] != joined["connection_id"] and peer["baseline_tick"] == 3
        run("drain", *expected, error="REVISION_CONFLICT")
        run("drain", "--expected-release-id", new["release_id"], "--expected-generation", str(generation),
            error="REVISION_CONFLICT")
        status(run("inspect"), "running", new)
        net("step", ticks=1)
        last = net("inspect", WORLDS)
        assert [item["tick"] for item in last] == [4, 0] and last[0]["state"]["key_owner"] == "alice"
        net("leave", caller="alice", connection_id=peer["connection_id"], authority_epoch=peer["authority_epoch"])
        report.update(ticks=second["ticks"], after_resume={"island": 4, "control": 0}, closed_seq=peer["closed_seq"],
                      generation=[generation, second["generation"]], quest="accepted", same_world_states=True)
    finally:
        if any(root.rglob("endpoint.json")):
            current = run("inspect")
            if current["phase"] == "switching":
                current = run("recover")
            stopped = run("stop", "--expected-release-id", current["release_id"])
            assert stopped["phase"] == "stopped"
        assert not any(root.rglob("endpoint.json")), "Authority still running"
    status(run("inspect"), "stopped", new)
    report["passed"] = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--controller", type=Path, help="完整解壓的 b3d-handover 執行檔，預設使用 Python 原始碼")
    args = parser.parse_args()
    if not __debug__:
        parser.error("需啟用 Python 斷言")
    if args.report:
        if args.report.exists():
            parser.error("請選擇未使用過的報告路徑")
        args.report.parent.mkdir(parents=True, exist_ok=True)
    report = {"passed": False, "platform": SYSTEM, "host": platform.platform(), "python": sys.version}
    try:
        with tempfile.TemporaryDirectory(prefix="b3d-handover-") as folder:
            report.update(controller_info(args.controller, Path(folder)))
            check(Path(folder) / "service", report)
    finally:
        if args.report:
            with args.report.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, indent=2)
                stream.write("\n")
    print(json.dumps({**report, "commands": len(report["commands"]),
                      "releases": [item["release_id"][:8] for item in report["releases"]]}))


if __name__ == "__main__":
    main()
