"""以獨立暫存目錄跑 M15-A06 同機對照。預設三輪，--ticks 可縮短作接線檢查。"""
import argparse
import hashlib
import concurrent.futures
import json
from pathlib import Path
import platform
import subprocess
import tempfile
import time
import uuid
if __package__:
    from .m15_endpoint import inputs_accounted, run as receive
else:
    from m15_endpoint import inputs_accounted, run as receive

BASE = Path(__file__).resolve().parents[1]
INSTANCES = ["island-a", "island-b"]


def run(executable, root, ticks, timeout, client, remote):
    endpoint = None
    def call(action, targets=INSTANCES, **parameters):
        nonlocal endpoint
        body = {"protocol": "1.0", "request_id": uuid.uuid4().hex,
                "operation": f"game.net.{action}", "targets": targets, "parameters": parameters}
        cmd = [executable, "--root", root]
        if executable.stem == "b3d-server":
            cmd.append("--request")
        execution = subprocess.run(cmd, input=json.dumps(body) + "\n",
                                   capture_output=True, text=True, encoding="utf-8", timeout=60)
        if not execution.stdout:
            raise RuntimeError(execution.stderr or f"{action} exited {execution.returncode}")
        result = json.loads(execution.stdout)
        if not result.get("success"):
            raise RuntimeError(result.get("error", result))
        endpoint = result["result"]["endpoint"]
        return result["result"]["items"]

    def join(player):
        result = call("join", player_id=player, caller=player, role="player", benchmark_grant=True)
        if not all(item["ready"] for item in result):
            raise RuntimeError("client did not confirm baseline")

    started = call("start", profile="benchmark", realtime=False, capacity=8, dynamic_bodies=64)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(join, [f"p{i}" for i in range(8)]))
        grants = root / "network/grants"
        if remote:
            print(json.dumps({"endpoint": endpoint, "grants": str(grants), "ticks": ticks,
                              "ready": True}), flush=True)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                load = call("inspect", INSTANCES[:1])[0]["load"]
                if load["complete"] or load["error"]:
                    break
                time.sleep(3)
            clients = None
        else:
            clients = receive(argparse.Namespace(grants=grants, endpoint=endpoint, ticks=ticks,
                                                 client=client, timeout=timeout))
        inspected = call("inspect", INSTANCES[:1])[0]
        load = inspected["load"]
        load["authority_epoch"] = inspected["authority_epoch"]
        if any(item["authority_epoch"] != load["authority_epoch"] for item in started):
            raise RuntimeError("authority changed during benchmark")
        if load["error"]:
            raise RuntimeError(load["error"])
        if load["complete"] and load["target_ticks"] != ticks:
            raise RuntimeError("benchmark duration mismatch")
        if clients:
            rounds = [load["warmup"], *load["rounds"]]
            queued = sum(row["combined"].get("packets", 0) for row in rounds)
            dropped = sum(row["combined"].get("coalesced", 0) for row in rounds)
            sent = sum(row["combined"].get("queued_bytes", 0) for row in rounds)
            clients["inputs_accounted"] = inputs_accounted(load, clients, ticks)
            clients["accounted"] = (clients["inputs_accounted"] and queued == ticks // 3 * 16
                                    and clients["frames"] + dropped == queued
                                    and clients["skipped"] == dropped
                                    and (dropped > 0 or clients["down_bytes"] == sent))
        return {"case": "M15-A06", "host": platform.platform(),
                "qualifies_as_S1": False, "input_source": "clients",
                "scope": ("遠端授權客戶端另附報告。" if remote else "同機 TCP。")
                         + "16 個原生客戶端分批提交固定路線，每三步核對全量快照，未量測落盤。",
                "server_sha256": hashlib.sha256(executable.with_name("b3d-server" + executable.suffix).read_bytes()).hexdigest(),
                "client_sha256": None if remote else hashlib.sha256(client.read_bytes()).hexdigest(),
                "target_ticks": ticks, "timed_out": load["cycle"] < ticks,
                "tick_rate": 60, "replication_interval": 3, "warmup_ticks_per_round": 1800,
                "measured_ticks_per_round": 7200, "clients": clients,
                "initial": started, "load": load}
    finally:
        call("stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=BASE / ".runtime/game/build/b3d-server.exe")
    parser.add_argument("--client", type=Path)
    parser.add_argument("--remote", action="store_true", help="等待授權遠端透過 m15_endpoint.py 連線")
    parser.add_argument("--ticks", type=int, default=27000)
    parser.add_argument("--timeout", type=float, default=1200)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not 1 <= args.ticks <= 27000 or args.ticks % 3 or args.timeout <= 0:
        parser.error("ticks must be a multiple of three in [3,27000] and timeout must be positive")
    client = args.client or args.exe.with_name("b3d-client" + args.exe.suffix)
    if not args.remote:
        client = client.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="m15-bench-") as tmp:
        report = run(args.exe.resolve(strict=True), Path(tmp), args.ticks, args.timeout, client, args.remote)
    result = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        args.output.write_text(result + "\n", encoding="utf-8")
    print(json.dumps({"case": report["case"], "output": str(args.output), "ticks": report["load"]["cycle"],
                      "timer": report["load"]["timer"],
                      "warmup": report["load"]["warmup"]["combined"],
                      "rounds": [r["combined"] for r in report["load"]["rounds"]],
                      "clients_verified": report["clients"] and report["clients"]["accounted"]
                      and report["clients"]["passed"]}) if args.output else result)
    if report["timed_out"] or (report["clients"] and not (report["clients"]["passed"] and report["clients"]["accounted"])):
        raise SystemExit(1)
