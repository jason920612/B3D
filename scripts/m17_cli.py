"""驗收 CLI 實際範例。以指定的 M17 宿主取代預設搜尋目錄。"""
import argparse
import json
from pathlib import Path
import shlex
import sys
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import game, store
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from b3d.game_commands_m17 import COMMANDS
from tests.test_cli import invoke


def run(exe, root):
    game.BINARY = game._HOSTS["game"] = exe.resolve()
    store.init(root, "碼頭支線")
    calls = []

    def call(*args):
        code, reply = invoke(*args, "--workspace", str(root))
        assert code == 0, reply
        calls.append([args, reply])
        return reply["result"]["items"][0]

    target = call("game", "runtime", "create", "coast", "--fixture", "counter")["instance_id"]
    for op in COMMANDS:
        shown = example(op)
        args = shlex.split(shown["cli"])[1:-1]
        req = parse_flags(args, "example")
        validate(req)
        assert req == shown["request"]
        args[args.index("run-a")] = target
        result = call(*args)
        if op == "game.effects.step":
            digest = result["digest"]
    repeat = call("game", "effects", "step", target, "--steps", "1")
    assert repeat["digest"] == digest
    gate = call("game", "effects", "inspect", target, "--system-id", "gate")
    assert gate["state"]["systems"]["gate"]["geometry_version"] == 2
    for invalid in [("--unknown", "A"), ("--limit", "65")]:
        code, error = invoke("game", "effects", "inspect", target, *invalid, "--workspace", str(root))
        assert code != 0 and error["error"]["code"] == "INVALID_ARGUMENT", error
    (root / "cli.json").write_text(json.dumps(calls, indent=2), encoding="utf8")
    print(root, digest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=ROOT / ".runtime/m17/check/b3d-game.exe")
    args = parser.parse_args()
    run(args.exe, ROOT / ".runtime/m17" / ("cli-" + uuid.uuid4().hex))
