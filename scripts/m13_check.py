"""以原生宿主和獨立資料夾重現 M13 驗收。"""
import argparse
import json
import platform
import subprocess
import tempfile
import uuid
from pathlib import Path


def check_timeline(call, asset):
    ids = ["guard"]
    play = dict(action="start", entity_ids=ids, graph_digest=asset["graph_digest"], tick=0)
    seq = dict(bindings={"lead": "guard"}, sequence_digest=asset["sequence_digest"])

    def inspect(name, tick, **kw):
        return call("animation.inspect", dict(entity_ids=ids, tick=tick, **kw), target=name)

    def control(name, action, tick, **kw):
        return call("cinematic.control", dict(seq, action=action, tick=tick, **kw), target=name)

    for name in ("preview-a", "preview-b"):
        call("animation.play", play, target=name)
        control(name, "play", 0)
    seek = control("preview-a", "seek", 0, time=9)
    assert seek["channels"]["camera"] == "close"
    assert inspect("preview-b", 0)["camera"] == "wide"
    first = [inspect("preview-b", i) for i in range(1, 9)]
    keys = [e["key"] for row in first for e in row["events"]]
    assert [k[2] for k in keys] == [0, 1, 1, 2], keys
    assert len({tuple(k) for k in keys}) == len(keys)
    inspect("preview-b", 1, rollback=True)
    assert not any(inspect("preview-b", i)["events"] for i in range(2, 9))
    control("preview-b", "skip", 8)
    control("preview-b", "skip", 8)
    after = inspect("preview-b", 8)
    assert len(after["transactions"]) == 1 and len(after["events"]) == 1
    assert "camera" not in after and "input_owner" not in after
    assert inspect("preview-a", 0)["cinematic"]["time"] == 9
    control("preview-a", "stop", 0)
    assert not inspect("preview-a", 0)["transactions"]
    return dict(keys=keys, seek=seek, after=after)


def check_play(call, asset):
    instance = call("play.start", {"mode": "headless", "manual": True}, target="island")["instance_id"]
    def do(name, **params):
        return call(name, params, target=instance)
    try:
        ids = ["p1"]
        start = do("animation.play", action="start", tick=1, entity_ids=ids,
                   graph_digest=asset["graph_digest"])
        seq = dict(sequence_digest=asset["sequence_digest"], bindings={"lead": "p1"})
        do("cinematic.control", **seq, action="play", tick=1)
        do("play.step", ticks=3)
        frame = do("animation.inspect", tick=3, entity_ids=ids)
        assert frame["actors"]["p1"]["playback_id"] == start["actors"]["p1"]["playback_id"]
        assert frame["input_owner"] == "cinematic" and frame["camera"] == "wide"
        assert frame["actors"]["p1"]["pose"]["curves"]["brow"] == .3
        call("cinematic.control", dict(seq, action="seek", tick=3, time=0),
             target=instance, error="INVALID_ARGUMENT")
        do("cinematic.control", **seq, action="skip", tick=4)
        do("cinematic.control", **seq, action="skip", tick=4)
        do("play.step", ticks=1)
        end = do("animation.inspect", tick=4, entity_ids=ids)
        assert len(end["transactions"]) == 1 and "input_owner" not in end
        assert sum(e["type"] == "cinematic.complete" for e in end["events"]) == 1
        return dict(frame=frame, end=end)
    finally:
        do("play.stop")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--output", type=Path, default=Path(".runtime/m13/results.json"))
    parser.add_argument("--only", nargs="+", default=["timeline", "pose", "motion", "rag"])
    args = parser.parse_args()
    report = {"platform": platform.platform(), "exe": str(args.exe), "tick_hz": 60,
              "registry": json.loads(subprocess.check_output([args.exe, "--registry"]))}
    args.output.parent.mkdir(exist_ok=True, parents=True)
    failures = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as root:
        def call(name, params, target="guard", error=None):
            req = dict(protocol="1.0", request_id=uuid.uuid4().hex, operation="game." + name,
                       targets=[target], parameters=params)
            proc = subprocess.run([args.exe, "--root", root], capture_output=True,
                                  input=json.dumps(req).encode(), timeout=90)
            reply = json.loads(proc.stdout)
            if error:
                assert not reply["success"] and reply["error"]["code"] == error, reply
                return reply["error"]
            assert reply["success"], (name, reply)
            return reply["result"]["items"][0]

        asset = call("animation.compile", dict(
            skeleton_ref={"bones": [{"id": "root"}]}, binding_ref={},
            clip_refs=[{"timebase": 30, "samples": [{"bones": {"root": {"translation": [0, 0, 0]}}}]}],
            graph_ref={"duration_ticks": 4, "markers": [{"id": "step", "tick": 2}, {"id": "start", "tick": 0}]},
            sequence_ref={"duration_ticks": 20, "tracks": [
                {"channel": "camera", "keys": [{"tick": 0, "value": "wide"}, {"tick": 8, "value": "close"}]},
                {"slot": "lead", "channel": "face", "keys": [{"tick": 0, "value": {"brow": .3}}]},
            ]}))
        report["asset"] = asset
        for case in args.only:
            try:
                if case == "timeline":
                    result = check_timeline(call, asset)
                elif case == "play":
                    result = check_play(call, asset)
                else:
                    module = __import__("m13_" + case)
                    result = module.check(call, asset["graph_digest"]) if case == "rag" else module.check(call)
                report[case] = dict(status="passed", evidence=result)
                print(case, "passed", flush=True)
            except Exception as exc:
                import traceback
                traceback.print_exc()
                report[case] = dict(status="failed", error=repr(exc))
                failures.append(case)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if failures:
        raise SystemExit("failed: " + ", ".join(failures))


if __name__ == "__main__":
    main()
