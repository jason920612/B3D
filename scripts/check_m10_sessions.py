"""驗證原生協議跨程序試玩、修理中存檔、失敗路線與分岔。"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--out", type=Path, default=Path(".runtime/m10/sessions"))
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    args.out.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="sessions-", dir=args.out.resolve()))
    print(root, flush=True)
    history = []

    def call(op, instance, **params):
        packet = dict(protocol="1.0", request_id=f"m10-{len(history)}", operation="game." + op,
                      workspace="island", branch="main", targets=[instance], parameters=params)
        run = subprocess.run([binary, "--root", root], input=json.dumps(packet).encode() + b"\n",
                             capture_output=True, timeout=300)
        reply = json.loads(run.stdout)
        history.append({"request": packet, "response": reply})
        (root / "requests.json").write_text(json.dumps(history, ensure_ascii=False), encoding="utf-8")
        if run.returncode or not reply.get("success"):
            raise RuntimeError(reply)
        return reply["result"]["items"][0]

    def expect(condition, message):
        if not condition:
            raise RuntimeError(message)

    a, b = [call("play.start", "island", seed=42)["instance_id"] for _ in range(2)]
    first = call("play.run", a, trace=True)
    expect(first["policy"]["done"] and first["observation"]["returned"], "完整路線未成功")
    with Path(first["trace"]).open(encoding="utf-8") as stream:
        next(stream)
        starts = [frame["tick"] for frame in map(json.loads, stream)
                  if any(e["type"] == "ability.resolved" and e["result"] == "started" for e in frame["events"])]
    expect(len(starts) == 2, "應中斷後重試")
    initial = call("player.observe", b, player_id="p1")
    expect(initial["tick"] == 0 and not initial["beacon"], "另一份實例被改動")
    middle = call("play.run", b, ticks=starts[-1] + 60, trace=False)["observation"]
    expect(middle["repair_ticks"] == 60 and middle["reserved"], "未停在修復中途")
    saved = call("play.save", b)
    c = call("play.restore", saved["snapshot_id"])["instance_id"]
    call("play.stop", b)
    resumed = call("play.step", c, ticks=60, expected_tick=middle["tick"])["observation"]
    expect(resumed["stage"] == "completed" and resumed["rewards"] == 1 and not resumed["fuses"],
           "讀檔後維修結算失敗")
    call("player.bind", c, player_id="p1", controller="cli", until_tick=resumed["tick"] + 100)
    packet = dict(player_id="p1", input_seq=1, target_tick=resumed["tick"] + 1,
                  actions=[{"action": "interact", "value": True}])
    for _ in range(2):
        expect(call("input.submit", c, **packet)["accepted"], "重送失敗")
    repeated = call("play.step", c, ticks=1)["observation"]
    expect(repeated["rewards"] == 1 and repeated["beacon"], "讀檔重送重發獎勵")
    blocked = call("play.start", "city", sealed_door=True)["instance_id"]
    failed = call("play.run", blocked, ticks=3600)
    expect(failed["policy"]["failed"] and not failed["observation"]["fuses"], "封門未導致路線失敗")
    summary = {"binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
               "tick": first["tick"], "save_tick": middle["tick"], "reward_count": repeated["rewards"],
               "isolated": a != b != c, "sealed_door": failed["policy"]["reason"]}
    (root / "report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary))


if __name__ == "__main__":
    main()
