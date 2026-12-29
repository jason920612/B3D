"""只核對 M19 契約、失敗門檻和輸入。真實編譯與試玩另見 m19_accept.py。"""
from pathlib import Path
import shlex
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError, game_commands_m19, game_commands_m19_source, game_commands_m19_player
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from b3d.m19bench import summarize
from b3d.m19validation import _route_comparison


def check_route():
    row = dict(world_id="harbor", seed=7)
    for name in ("baseline", "fixed", "closed_loop"):
        row[name] = dict(initial={"instance_id": name}, last={"instance_id": name},
                         states=[[1, "trace"]], state_fields=["tick", "digest"], ticks=1,
                         inputs=[["walk"]], authority=["reward"], checkpoints=[], observations=[],
                         verdict="pass")
    result = _route_comparison(row)
    assert result["matching_states"] and result["matching_decisions"]
    row["closed_loop"]["states"][0][1] = "different"
    assert not _route_comparison(row)["matching_states"]
    row["fixed"]["authority"].append("reward")
    assert not _route_comparison(row)["matching_decisions"]


def main():
    commands = [*game_commands_m19.COMMANDS, *game_commands_m19_source.COMMANDS, *game_commands_m19_player.COMMANDS]
    for name in commands:
        shown = example(name)
        request = parse_flags(shlex.split(shown["cli"])[1:-1], "example")
        validate(request)
        assert request == shown["request"], name
        request["parameters"]["unknown_parameter"] = 3
        try:
            validate(request)
        except B3DError as exc:
            assert exc.code == "INVALID_ARGUMENT"
        else:
            raise AssertionError(name)
    baseline = dict(peak_bytes=100, errors=[], p95_ns=100)
    for candidate, expected in (({"p95_ns": 0}, "inconclusive"), ({"peak_bytes": 106}, "fail"),
                                ({"errors": [1]}, "fail"), ({"p95_ns": 95}, "fail"), ({}, "pass")):
        pair = dict(baseline=baseline, candidate={**baseline, "p95_ns": 10, **candidate})
        assert summarize({"pairs": [pair]*10})["verdict"] == expected
    check_route()
    print(len(commands), "M19 command examples and rejection paths, 5 gates and 3 route comparisons passed")


if __name__ == "__main__":
    main()
