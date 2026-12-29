"""在已試啟動候選、尚未提交新指標時中斷管理程序。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20_handover as service
from scripts.check_m20_handover import controller_info, controller_options

BASE = ROOT / "dist/B3D-M20-preview-17b4d51a/index.json"
CANDIDATE = ROOT / ".runtime/m20/repro/packages/index.json"
BASE_PIN = "66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec"
CANDIDATE_PIN = "9b551fcdab4d4aeac36a9de0048849a47f0271848c51925f173f4d366f9b1b75"
PRIOR = ROOT / "dist/B3D-M20-preview-67d3b968/index.json"
PRIOR_PIN = "91d0c72e940cf50c739692a395f331d0efc75ccbdfa43115b4f70c9135977512"


def interrupt(mode, arguments):
    original = service.activate

    def activated(package, targets, previous):
        ticks = original(package, targets, previous)
        if package["index_sha256"] == CANDIDATE_PIN:
            assert ticks == {"east": 7, "west": 0}
            if mode == "crash":
                os._exit(91)
            raise service.Failure("EXECUTION_FAILED", "Injected candidate rejection")
        return ticks

    service.activate = activated
    sys.argv = [__file__, *arguments]
    return service.main()


def interrupt_controller(command, state):
    """只中斷本次啟動的管理程序，讓已取得鎖的原生候選繼續執行。"""
    deadline = time.monotonic() + 40
    with subprocess.Popen(command, **controller_options(True, state.parent.parent), stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
        try:
            while child.poll() is None and time.monotonic() < deadline:
                try:
                    current = json.loads(state.read_bytes())
                except (PermissionError, FileNotFoundError):
                    time.sleep(.001)
                    continue
                if current["phase"] != "switching":
                    time.sleep(.002)
                    continue
                pending = current["pending"]
                assert pending["index_sha256"] == CANDIDATE_PIN
                checkpoint = service.checkpoint(pending)
                try:
                    worlds = json.loads(checkpoint.read_bytes())["state"]["worlds"]
                except (PermissionError, FileNotFoundError):
                    time.sleep(.001)
                    continue
                active = [name for name, world in worlds.items() if world["active"]]
                if not active:
                    time.sleep(.001)
                    continue
                child.kill()
                child.communicate(timeout=5)
                assert child.returncode != 0 and "east" in active
                assert {key: world["tick"] for key, world in worlds.items()} == {"east": 7, "west": 0}
                # 允許已送出的原生啟動請求完成。檢查點停止變更才交給 recover。
                for _ in range(10):
                    saved = checkpoint.read_bytes()
                    time.sleep(.5)
                    if checkpoint.read_bytes() == saved:
                        break
                else:
                    raise AssertionError("Candidate checkpoint still changing")
                return {"returncode": child.returncode, "active_before_interrupt": active,
                        "interruption": "controller-process-killed"}
            raise AssertionError(("Missed candidate activation", child.poll()))
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate(timeout=5)


def test(root, controller):
    cases = []
    commands = []
    state = root / "service.json"
    cwd = root.parent

    def cli(*args, fail=None, operation=None, params=None, expected_error=None):
        invocation = ["--root", str(root), *args]
        helper = bool(fail and (fail == "reject" or not controller["frozen"]))
        command = [sys.executable, "-B", __file__, "--inject", fail] if helper else controller["controller"]
        record = {"command": command + invocation, "python_fault_helper": helper,
                  "frozen": controller["frozen"] and not helper, "operation": operation}
        commands.append(record)
        if fail == "crash" and controller["frozen"]:
            record.update(interrupt_controller(command + invocation, state))
            return
        payload = {"protocol": "1.0", "request_id": "check", "operation": operation,
                   "targets": ["east"], "parameters": params or {}}
        result = subprocess.run(command + invocation, **controller_options(record["frozen"], cwd),
                                input=json.dumps(payload).encode(),
                                capture_output=True, timeout=40)
        record["returncode"] = result.returncode
        if fail == "crash":
            assert result.returncode == 91, result
            return
        value = json.loads(result.stdout)
        record["response"] = value
        if operation:
            record["request"] = payload
        if expected_error:
            assert result.returncode != 0 and value["error"]["code"] == expected_error, value
            return value["error"]["code"]
        if fail:
            assert result.returncode == 7 and value["error"]["message"] == "Injected candidate rejection", value
            return
        assert result.returncode == 0 and value["success"], value
        return value["result"]

    first = cli("start", "--index", str(BASE), "--index-sha256", BASE_PIN,
                "--target", "east", "--target", "west")
    expected = ["--expected-release-id", first["release_id"], "--expected-generation", "1"]
    try:
        cli("request", operation="game.net.step", params={"ticks": 7})
        for mode in ("reject", "crash"):
            cli("drain", *expected)
            cli("switch", *expected, "--index", str(CANDIDATE), "--index-sha256",
                CANDIDATE_PIN, fail=mode)
            if mode == "crash":
                interrupted = json.loads(state.read_bytes())
                assert interrupted["phase"] == "switching"
                assert service.offline(interrupted["current"]) and not service.offline(interrupted["pending"])
                cli("recover")
                assert service.offline(interrupted["pending"])
            current = cli("inspect")
            assert current["release_id"] == first["release_id"] and current["generation"] == 1
            assert current["phase"] == "running" and current["authority_locked"]
            assert current["ticks"] == {"east": 7, "west": 0}
            item = cli("request", operation="game.net.inspect")["items"][0]
            assert item["tick"] == 7 and item["handshake"] == first["handshake"]
            assert len(list(root.rglob("endpoint.json"))) == 1
            cases.append(dict(mode=mode, phase=current["phase"], ticks=current["ticks"],
                              release_id=current["release_id"], generation=current["generation"]))
        item = cli("request", operation="game.net.step", params={"ticks": 1})["items"][0]
        assert item["tick"] == 8
    finally:
        current = cli("inspect")
        if current["phase"] == "switching":
            current = cli("recover")
        cli("stop", "--expected-release-id", current["release_id"])
        assert not list(root.rglob("endpoint.json"))
    root = root / "prior"
    prior = cli("start", "--index", str(PRIOR), "--index-sha256", PRIOR_PIN, "--target", "east")
    expected = ["--expected-release-id", prior["release_id"], "--expected-generation", "1"]
    try:
        join = cli("request", operation="game.net.join", params={"caller": "alice",
                   "player_id": "alice", "role": "player", "handshake": prior["handshake"]})["items"][0]
        session = {"caller": "alice", "connection_id": join["connection_id"],
                   "authority_epoch": join["authority_epoch"]}
        with service.exclusive(root / "service.lock"):
            cli("drain", *expected, expected_error="WAIT_TIMEOUT")
        cli("drain", *expected)
        refusal = cli("switch", *expected, "--index", str(BASE), "--index-sha256", BASE_PIN,
                      expected_error="REVISION_CONFLICT")
        restored = cli("recover")
        assert restored["release_id"] == prior["release_id"] and restored["generation"] == 1
        cli("request", operation="game.input.submit", params={**session, "player_id": "alice",
            "target_tick": 1, "input_seq": 1, "actions": [{"action": "interact", "value": True}]})
        cli("request", operation="game.net.step", params={"ticks": 1})
        continued = cli("request", operation="game.net.inspect", params=session)["items"][0]
        assert continued["closed_seq"] == continued["tick"] == 1
        assert continued["authority_epoch"] == join["authority_epoch"]
    finally:
        cli("stop", *expected)
        assert not list(root.rglob("endpoint.json"))
    return {**controller, "platform": sys.platform, "passed": True, "cases": cases, "resumed_tick": item["tick"],
            "commands": commands, "python_fault_helper_calls": sum(c["python_fault_helper"] for c in commands),
            "frozen_calls": sum(c["frozen"] for c in commands),
            "index_sha256": [BASE_PIN, CANDIDATE_PIN, PRIOR_PIN], "mismatch": refusal,
            "continued_old_session": {"release_id": prior["release_id"], "closed_seq": 1}}


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Enable Python assertions")
    if sys.argv[1:2] == ["--inject"]:
        raise SystemExit(interrupt(sys.argv[2], sys.argv[3:]))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--controller", type=Path, help="完整解壓的 b3d-handover 執行檔，預設使用 Python 原始碼")
    args = parser.parse_args()
    if args.report and args.report.exists():
        parser.error("請選擇未使用過的報告路徑")
    with tempfile.TemporaryDirectory(prefix="handover-faults-") as workspace:
        report = test(Path(workspace) / "service", controller_info(args.controller, Path(workspace)))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2)
    print(json.dumps({**report, "commands": len(report["commands"])}))
