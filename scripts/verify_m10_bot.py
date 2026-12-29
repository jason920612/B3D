"""Run the standalone island player and audit its public input/observation trace."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LANDMARKS = ["accepted", "fuse", "city", "tower_parking", "tower_entry", "completed", "harbor"]
BUDGET = 36000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def audit(path):
    evidence = {}
    repairs = []
    boundaries = []
    stairs = set()
    weather = []
    acquisitions = 0
    with path.open(encoding="utf-8") as source:
        header = json.loads(next(source))
        require(header["format"] == "island.trace.1", "回放格式不符")
        previous = header["initial"]
        require(previous["tick"] == 0 and not previous["beacon"] and previous["rewards"] == 0,
                "獨立試玩須從未通電的新實例開始")
        for tick, line in enumerate(source, 1):
            frame = json.loads(line)
            obs = frame["observation"]
            require(frame["tick"] == obs["tick"] == tick <= BUDGET, f"回放步序不符 {tick}")
            require(len(frame["digest"]) == 64, f"缺少權威摘要 {tick}")
            actions = {a["action"]: a["value"] for a in frame["actions"]}
            events = frame["events"]
            for event in events:
                if event["type"] == "region.crossed":
                    require(event["result"] == "ready" and obs["driving"], "非駕車跨區或分區未就緒")
                    boundaries.append(event["target"])
                if event["type"] == "character.stepped":
                    stairs.add(event["target"])
                if event["type"] == "weather.changed":
                    weather.append(event["target"])
            require(len(actions) == len(frame["actions"]), f"同一步重複動作 {tick}")
            require(0 <= obs["fuses"] <= 1 and previous["rewards"] <= obs["rewards"] <= 1,
                    f"物品或獎勵重複 {tick}")
            if obs["fuses"] > previous["fuses"]:
                acquisitions += 1
            if actions.get("jump") and previous.get("blocked"):
                evidence.setdefault("jump_after_contact", tick)
            if actions.get("ui") == "pickup":
                require(obs["fuses"] == 0 and obs["stage"] == "accepted", "隔門取得物品")
                require(any(e["target"] == "fuse" and e["result"] == "rejected" and
                            e["reason"] == "occluded" for e in events), "缺少隔門拒絕事件")
                evidence.setdefault("pickup_probe", tick)
            if obs["driving"]:
                if obs["speed_mps"] > 1:
                    evidence.setdefault("outbound", tick)
                if obs["speed_mps"] < -1:
                    evidence.setdefault("reverse", tick)
                if actions.get("brake", 0) > 0:
                    evidence.setdefault("brake", tick)
            if previous["stage"] != "repairing" and obs["stage"] == "repairing":
                repairs.append(tick)
            if previous["stage"] == "repairing" and obs["stage"] != "repairing":
                if obs["stage"] == "equipped":
                    require(actions.get("ui") == "cancel" and tick - repairs[-1] == 119 and
                            obs["fuses"] == 1 and not obs["rewards"] and not obs["beacon"],
                            f"取消修復狀態不符 {tick}")
                    evidence["cancel"] = tick
                elif obs["stage"] == "completed":
                    require(tick - repairs[-1] == 120 and obs["fuses"] == 0 and
                            obs["rewards"] == 1 and obs["beacon"], f"修復提交不符 {tick}")
                    evidence["commit"] = tick
            previous = obs
    require(previous["tick"] > 0, "缺少輸入")
    require(boundaries == ["256", "512", "512", "256"], f"跨區順序錯誤 {boundaries}")
    require(weather == ["dusk", "rain", "night"], f"天候順序錯誤 {weather}")
    require(len(repairs) == 2 and acquisitions == 1, "修復次數或唯一物品交易不符")
    required = ["jump_after_contact", "pickup_probe", "outbound", "brake", "cancel", "commit", "reverse"]
    require(all(k in evidence for k in required), f"缺少必要操作 {set(required) - evidence.keys()}")
    require(all(evidence[a] < evidence[b] for a, b in zip(required, required[1:])), "操作順序錯誤")
    require(previous["returned"] and not previous["driving"] and previous["beacon"] and
            previous["rewards"] == 1 and previous["fuses"] == 0, "返港狀態不符")
    stations = previous["landmarks"]
    require([station["id"] for station in stations] == LANDMARKS and
            all(a["tick"] < b["tick"] for a, b in zip(stations, stations[1:])), "地標順序錯誤")
    return {"landmarks": stations, "actions": evidence, "tick": previous["tick"], "digest": frame["digest"],
            "boundaries": boundaries, "weather": weather, "step_supports": sorted(stairs)}


def run(binary, folder, label, *args):
    result = subprocess.run([binary, *args], cwd=folder, capture_output=True, timeout=600)
    (folder / f"{label}.json").write_bytes(result.stdout)
    (folder / f"{label}.stderr").write_bytes(result.stderr)
    require(result.returncode == 0, f"{label} 執行失敗，請查看 {folder}")
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / ".runtime/game/build/b3d-island.exe")
    parser.add_argument("--out", type=Path, default=ROOT / ".runtime/m10/bot")
    parser.add_argument("--windowed-replay", action="store_true", help="無視窗驗收後，以遊戲視窗重播同一軌跡")
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    args.out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="route-", dir=args.out.resolve()))
    print(folder, flush=True)
    trace = folder / "island.jsonl"
    saved = folder / "island.save.json"
    result = run(binary, folder, "headless", "--headless", "--trace", trace, "--ticks", str(BUDGET), "--save", saved)
    require(result["policy"].get("done"), f"自主玩家失敗 {result['policy']}")
    report = audit(trace)
    restored = run(binary, folder, "restored", "--headless", "--load", saved)
    require(result["saved"] and restored["loaded"] and restored["observation"]["rewards"] == 1 and
            restored["observation"]["returned"] and restored["observation"]["beacon"] and
            restored["digest"] == result["digest"], "獨立版讀檔後任務或獎勵不符")
    replay = run(binary, folder, "replay", "--headless", "--replay", trace, "--ticks", str(BUDGET))
    require(replay["replayed"] and all(result[k] == replay[k] == report[k] for k in ("digest", "tick")),
            "回放未通過")
    report.update(binary_sha256=hashlib.sha256(binary.read_bytes()).hexdigest(),
                  headless_replay=True, offline_restore=True, windowed_replay="not_run")
    if args.windowed_replay:
        windowed = run(binary, folder, "windowed", "--replay", trace)
        require(windowed["replayed"] and all(windowed[k] == report[k] for k in ("digest", "tick")),
                "視窗回放未通過")
        report["windowed_replay"] = "passed"
    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    (folder / "report.json").write_text(encoded, encoding="utf-8")
    print(encoded)


if __name__ == "__main__":
    main()
