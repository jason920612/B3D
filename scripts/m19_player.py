"""重驗 M19 玩家與回放。可指定 A02 檢查多世界排程。原始證據留在獨立工作空間。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from uuid import uuid4

REPO = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=REPO / ".runtime/game/build/b3d-game.exe")
    parser.add_argument("--only", choices=("A01", "A02", "A03", "A04"))
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    root = REPO / ".runtime/m19"
    root.mkdir(exist_ok=True, parents=True)
    out = Path(mkdtemp(prefix="island-", dir=root))
    workspace = out / "workspace"
    print(out, flush=True)

    # Select this build in the verification subprocess only. Use the normal parser,
    # request validation, command routing, protocol and native bridge throughout.
    entry = ("import sys; from pathlib import Path; from b3d import game,cli; "
             "game._HOSTS['game']=Path(sys.argv.pop(1)); sys.exit(cli.main())")

    def cli(*words, request=None):
        call = subprocess.run([sys.executable, "-c", entry, str(binary), *words, "--json"],
                              cwd=REPO, input=json.dumps(request).encode() if request else b"",
                              capture_output=True, timeout=240)
        if call.returncode:
            raise RuntimeError((call.stdout + call.stderr).decode("utf-8", errors="replace")[-3000:])
        reply = json.loads(call.stdout)
        assert reply["success"], reply
        return reply["result"]

    cli("workspace", "init", "trial", "--path", str(workspace))

    def run(target=workspace, **parameters):
        req = dict(protocol="1.0", operation="game.trial.island", request_id=uuid4().hex,
                   workspace=str(target), branch="main", targets=["coast"], parameters=parameters)
        result = cli("execute", "--stdin", request=req)
        print(result["replay_id"], result["verdict"], result["reason"], result["ticks"], flush=True)
        return result

    summary = {}
    if args.only == "A02":
        import m19_accept
        from b3d import game
        game._HOSTS["game"] = binary
        summary["A02"] = m19_accept.trial(workspace, "lighthouse_route_v1")
    if args.only in (None, "A01"):
        rules = run(suite_id="lighthouse_route_v1", seed=42)
        assert rules["verdict"] == "pass", rules["observations"][-1]
        external = run(suite_id="lighthouse_route_v1", seed=42,
                       external_frames=[r["actions"] for r in rules["inputs"]])
        for report, controller in ((rules, "bot"), (external, "cli")):
            assert report["binding"]["controller"] == controller
            assert report["rejected"][0]["code"] == "PERMISSION_DENIED"
            assert report["verdict"] == "pass" and report["reward_count"] == 1
            assert report["events"] == ["accepted", "fuse", "city", "disembark", "stairs", "repair"]
            assert all(r["accepted"] and r["target_tick"] == i == r["input_seq"]
                       for i, r in enumerate(report["inputs"], 1))
        assert rules["states"] == external["states"] and rules["instance_id"] != external["instance_id"]
        summary["A01"] = dict(ids=[rules["replay_id"], external["replay_id"]],
                              ticks=external["ticks"], events=external["events"])
    if args.only in (None, "A03"):
        bad = run(suite_id="lighthouse_rain_blocked_v1", seed=7)
        assert bad["verdict"] == "fail" and bad["reason"] == "door_sealed"
        assert bad["last"]["weather"] == "rain" and bad["ticks"] > bad["reduced"]["ticks"]
        other = out / "second"
        cli("workspace", "init", "second", "--path", str(other))
        replay = run(other, replay_id=bad["replay_id"], recording=bad)
        assert replay["reproduced"] and replay["failure_event"] == bad["failure_event"]
        reduced = run(replay_id=bad["reduced"]["replay_id"])
        assert reduced["reproduced"] and reduced["failure_event"] == bad["failure_event"]
        tick = next(r["target_tick"] for r in bad["inputs"]
                    if any(a["action"] == "move" for a in r["actions"]))
        changed = run(replay_id=bad["replay_id"], replace={"tick": tick, "actions": []})
        diff = changed["first_divergence"]
        assert not changed["reproduced"] and diff["tick"] == tick and diff["field"] == "position_m", diff
        assert any(e["divergence"] and e["tick"] == tick for e in changed["timeline"]["events"])
        summary["A03"] = dict(ids=[r["replay_id"] for r in (bad, replay, reduced, changed)],
                              original=bad["ticks"], reduced=reduced["ticks"], divergence=diff)
    if args.only in (None, "A04"):
        multiplayer = run(suite_id="key_contest_v1", seed=11)
        assert multiplayer["verdict"] == "pass" and len(multiplayer["inputs"]) == 2
        assert multiplayer["original"] == multiplayer["replay"]
        replay = run(replay_id=multiplayer["replay_id"])
        assert replay["reproduced"] and not replay["replay"]["external_writes"]
        summary["A04"] = dict(ids=[multiplayer["replay_id"], replay["replay_id"]],
                              winner=replay["original"]["winner"], digest=replay["original"]["digest"])
    (out / "results.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
