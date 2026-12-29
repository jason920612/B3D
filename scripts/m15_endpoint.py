"""從已授權 SSH 的本機轉送埠，啟動 16 個受限量測 M15-A06 用戶端。"""
import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import time
import uuid


def loopback(value):
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", value)
    if not match or int(match[1]) > 65535:
        raise argparse.ArgumentTypeError("僅接受 127.0.0.1:1 至 127.0.0.1:65535")
    return value


PLAYERS = {(world, f"p{i}") for world in ("island-a", "island-b") for i in range(8)}


def read_grants(directory):
    """只保留組成請求必要的欄位。金鑰由各原生用戶端自行讀取。"""
    if (directory / "network").exists():
        raise ValueError("授權資料夾不可含管理端點")
    peers = []
    fields = ("authority_epoch", "caller", "player_id", "connection_id", "instance_id")
    for path in sorted(directory.glob("*.json")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
            raise ValueError("授權檔須為不超過 4096 bytes 的普通檔案")
        if os.name == "posix" and (path.stat().st_mode & 0o077 or path.stat().st_uid != os.geteuid()):
            raise ValueError("授權檔須限目前帳戶讀取")
        if str(uuid.UUID(path.stem)) != path.stem:
            raise ValueError("授權資料夾不可放入管理憑證或其他 JSON")
        record = json.loads(path.read_text(encoding="utf-8"))
        if (record["version"] != 1 or record["operation"] != "game.net.benchmark"
                or record["connection_id"] != path.stem or record["caller"] == "owner"
                or record["expires_at"] <= time.time()
                or not all(isinstance(record[k], str) and 0 < len(record[k]) <= 128 for k in fields)):
            raise ValueError("不符量測授權格式或已過期")
        peers.append({k: record[k] for k in fields})
    if (len(peers) != 16 or {(p["instance_id"], p["player_id"]) for p in peers} != PLAYERS
            or len({p["authority_epoch"] for p in peers}) != 1):
        raise ValueError("須為同一任期的兩個實例，每個實例各有 8 名不同玩家")
    return peers


def expected_inputs(ticks):
    """按固定批次和每輪邊界重算序號、上行負載和輸入筆數。"""
    starts = [1, *range(61, ticks + 1, 30)]
    rounds = []
    for base in range(0, ticks, 9000):
        size = min(ticks - base, 9000)
        rounds.append(dict(first_seq=base + 1, last_seq=base + size,
                           warmup=min(size, 1800), measured=max(0, size - 1800)))
    return dict(count=ticks, first_seq=1, last_seq=ticks, batches=len(starts),
                up_bytes=ticks + sum(len(str(i)) + 1 for i in starts), rounds=rounds)


def inputs_accounted(load, clients, ticks):
    """逐一核對客戶端與權威端，拒絕缺漏、重複、跨輪抵銷和不同任期。"""
    if type(ticks) is not int or ticks % 3 or not 3 <= ticks <= 27000:
        return False
    expected = expected_inputs(ticks)
    canonical = json.dumps(expected, sort_keys=True)
    try:
        if (not load["authority_epoch"] or clients["authority_epoch"] != load["authority_epoch"]
                or clients["ticks"] != ticks or load["cycle"] != ticks or load["target_ticks"] != ticks
                or not load["complete"] or load["error"] or clients["inputs_submitted"] != ticks * 16
                or clients["up_bytes"] != expected["up_bytes"] * 16):
            return False
        for source, rows in (("client", clients["clients"]), ("server", load["inputs"])):
            if len(rows) != 16 or {(r["instance_id"], r["player_id"]) for r in rows} != PLAYERS:
                return False
            for row in rows:
                if source == "server" and row["consumed"] != ticks:
                    return False
                if json.dumps(row["inputs"], sort_keys=True) != canonical:
                    return False
    except (KeyError, TypeError):
        return False
    return True


def benchmark(args, peer):
    params = {k: v for k, v in peer.items() if k != "instance_id"}
    params.update(endpoint=args.endpoint, ticks=args.ticks)
    request = {"protocol": "1.0", "request_id": uuid.uuid4().hex,
               "operation": "game.net.benchmark", "targets": [peer["instance_id"]], "parameters": params}
    summary = {"instance_id": peer["instance_id"], "player_id": peer["player_id"], "complete": False}
    started = time.monotonic()
    try:
        with subprocess.Popen([str(args.client), "--root", str(args.grants), "--request"],
                              text=True, encoding="utf-8", stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            try:
                output, _ = process.communicate(json.dumps(request) + "\n", timeout=args.timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                summary["error"] = "WAIT_TIMEOUT"
                return summary
            response = json.loads(output)
            if response.get("request_id") != request["request_id"]:
                raise ValueError("request_id")
            if process.returncode or response.get("success") is not True:
                code = response.get("error", {}).get("code")
                known = ("PERMISSION_DENIED", "REVISION_CONFLICT", "WAIT_TIMEOUT", "WORKER_LOST",
                         "INVALID_ARGUMENT", "RESOURCE_EXHAUSTED", "NOT_FOUND", "UNSUPPORTED_PROTOCOL")
                summary["error"] = code if code in known else "EXECUTION_FAILED"
                return summary
            item, = response["result"]["items"]
            for name in ("frames", "skipped", "last_tick", "down_bytes"):
                if type(item[name]) is not int or item[name] < 0:
                    raise ValueError(name)
                summary[name] = item[name]
            for name in ("instance_id", "player_id", "authority_epoch"):
                if item[name] != peer[name]:
                    raise ValueError(name)
            if item["inputs"] != expected_inputs(args.ticks):
                raise ValueError("inputs")
            summary["inputs"] = item["inputs"]
            if re.fullmatch("[a-f0-9]{64}", item.get("baseline_id", "")):
                summary["baseline_id"] = item["baseline_id"]
            summary["complete"] = (item["frames"] > 0 and item["down_bytes"] > 0
                                   and item["last_tick"] == args.ticks
                                   and item["frames"] + item["skipped"] == args.ticks // 3)
            if not summary["complete"]:
                summary["error"] = "INCOMPLETE"
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        summary["error"] = "CLIENT_FAILURE"
    finally:
        summary["elapsed_seconds"] = round(time.monotonic() - started, 6)
    return summary


def run(args):
    peers = read_grants(args.grants)
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        sessions = list(pool.map(lambda peer: benchmark(args, peer), peers))
    return {"case": "M15-A06", "scope": "benchmark_clients", "platform": platform.platform(),
            "authority_epoch": peers[0]["authority_epoch"], "ticks": args.ticks,
            "passed": all(row["complete"] for row in sessions), "clients": sessions,
            "frames": sum(row.get("frames", 0) for row in sessions),
            "inputs_submitted": sum(row.get("inputs", {}).get("count", 0) for row in sessions),
            "up_bytes": sum(row.get("inputs", {}).get("up_bytes", 0) for row in sessions),
            "down_bytes": sum(row.get("down_bytes", 0) for row in sessions),
            "skipped": sum(row.get("skipped", 0) for row in sessions)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", required=True, type=Path, help="b3d-client 執行檔")
    parser.add_argument("--endpoint", required=True, type=loopback, help="已轉送的本機埠")
    parser.add_argument("--grants", required=True, type=Path, help="只含這輪 16 份授權的私人目錄")
    parser.add_argument("--ticks", type=int, default=27000)
    parser.add_argument("--timeout", type=float, default=1200, help="單一用戶端的等待上限（秒）")
    parser.add_argument("--out", required=True, type=Path, help="另存新 JSON，不可放入授權目錄")
    args = parser.parse_args()
    if not 3 <= args.ticks <= 27000 or args.ticks % 3 or not 0 < args.timeout <= 1800:
        parser.error("ticks 應為 3 至 27000 的 3 倍數，timeout 應大於零且不超過 1800")
    args.client = args.client.resolve()
    args.grants = args.grants.resolve()
    if not args.client.is_file() or not args.grants.is_dir():
        parser.error("請提供用戶端執行檔和授權目錄")
    if (args.out.exists() or not args.out.parent.is_dir()
            or args.grants in args.out.resolve().parents):
        parser.error("請指定授權目錄外尚未使用的報告路徑")
    try:
        result = run(args)
        with args.out.open("x", encoding="utf-8") as target:
            json.dump(result, target, ensure_ascii=False, indent=2)
            target.write("\n")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        parser.error("無法讀取完整授權或建立報告，請檢查檔名、權限、任期及有效時間")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
