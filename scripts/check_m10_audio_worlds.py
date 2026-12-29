"""驗證原生雙世界混音、跨程序接續與無聲遊戲摘要。僅使用記憶體及離線輸出。"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import uuid
import wave

from check_m10_audio import check


def verify(game, root):
    def run(operation, target, error=None, **params):
        packet = dict(protocol="1.0", request_id=str(uuid.uuid4()), targets=[target],
                      operation="game." + operation, parameters=params)
        result = subprocess.run([game, "--root", root], input=json.dumps(packet) + "\n",
                                capture_output=True, text=True, encoding="utf-8", timeout=90)
        reply = json.loads(result.stdout)
        if error:
            assert reply["error"]["code"] == error, reply
            return
        assert result.returncode == 0 and reply["success"], reply
        return reply["result"]["items"][0]

    def inspect(target):
        return run("audio.inspect", target)["audio"]["inspect"]

    def at(target, ticks):
        run("play.step", target, ticks=ticks)
        return inspect(target)

    snapshot = dict(id="dock", priority=7, transition_frames=1800,
                    buses=dict(world=dict(to="effects"), effects=dict(gain_db=-6, solo=True)),
                    loops=dict(wind=dict(begin=16, end=1019)))
    candidates = [dict(id="wharf", priority=7), dict(id="aa", priority=3), snapshot]
    schedule = [dict(tick=2, snapshot=s) for s in candidates]
    events = [dict(tick=0, play_key="wind", cue_id="wind")]
    render = run("audio.render", "weather", end_tick=6, block_frames=113, events=events, snapshots=schedule)
    other = run("audio.preview", "weather", end_tick=6, block_frames=2048, events=events, snapshots=schedule[::-1])
    plain = run("audio.preview", "weather", end_tick=6, events=events)
    assert render["pcm_digest"] == other["pcm_digest"] != plain["pcm_digest"]
    assert render["snapshot"] == other["snapshot"] == snapshot and render["snapshot_sample"] == 1600
    assert render["voices"][0]["cursor"] == 16 + 4800 % 1003
    assert render["buses"]["ui"]["mute"] and not render["buses"]["world"]["mute"]
    crop = run("audio.render", "weather", start_tick=3, end_tick=6, events=events, snapshots=schedule)
    with wave.open(render["path"], "rb") as wav:
        wav.setpos(2400)
        assert hashlib.sha256(wav.readframes(2400)).hexdigest() == crop["pcm_digest"]
    # A nested route must actually traverse its parent fader, including solo exclusion.
    pulse = [dict(tick=0, cue_id="pulse", play_key="test")]
    muted = dict(id="muted", buses=dict(effects=dict(to="ui"), ui=dict(mute=True)))
    quiet = run("audio.preview", "weather", events=pulse, end_tick=1, snapshots=[dict(tick=0, snapshot=muted)])
    assert quiet["first_nonzero_frame"] is None and quiet["buses"]["effects"]["peak"][0] > 0
    solo = dict(id="solo", buses=dict(world=dict(to="effects", solo=True)))
    assert run("audio.preview", "weather", events=pulse, end_tick=1,
               snapshots=[dict(tick=0, snapshot=solo)])["first_nonzero_frame"] is None

    a, b, continuous = [run("play.start", "island", mode="headless", weather="rain")["instance_id"]
                        for _ in range(3)]
    assert len({a, b, continuous}) == 3
    for target in (a, continuous):
        run("audio.mix", target, voice_budget=16, target_tick=5, snapshot={"id": "normal"})
        for item in candidates:
            planned = run("audio.mix", target, voice_budget=1, target_tick=2, snapshot=item)
        assert planned["audio"]["sample"] == 1600 and planned["audio"]["snapshot"] == snapshot
    untouched = run("audio.inspect", a)
    invalid = [dict(id="cycle", buses=dict(world=dict(to="effects"), effects=dict(to="world"))),
               dict(id="unknown", buses=dict(missing=dict(to="master"))),
               dict(id="short", loops=dict(wind=dict(begin=17, end=17))),
               dict(id="one-shot", loops=dict(pulse=dict(begin=0, end=15))),
               dict(id="invalid", transition_frames=-1)]
    for item in invalid:
        run("audio.mix", a, "INVALID_ARGUMENT", target_tick=3, snapshot=item)
    run("audio.mix", a, "IDEMPOTENCY_CONFLICT", target_tick=2, snapshot=dict(snapshot, priority=1))
    assert untouched == run("audio.inspect", a)
    assert at(a, 1)["snapshot"] == {}
    changed = at(a, 1)
    assert changed["snapshot_sample"] == 1600 and changed["buses"]["world"]["to"] == "effects"
    assert changed["buses"]["effects"]["remaining"] == 1000
    assert sum(v["virtual"] for v in changed["voices"]) == 1
    assert next(v["cursor"] for v in changed["voices"] if v["cue_id"] == "wind") == 16 + 1600 % 1003
    saved = run("play.save", a)["snapshot_id"]
    restored = run("play.restore", saved, mode="headless")["instance_id"]
    # Queue an unrelated future change mid-transition to check compaction on edit.
    run("audio.mix", a, target_tick=6, mute=True)
    resumed = at(a, 1)
    assert resumed["buses"]["effects"]["remaining"] == 200
    assert resumed == at(continuous, 3) == at(restored, 1)
    unchanged = at(b, 3)
    assert unchanged["snapshot"] == {} and unchanged["buses"]["world"]["to"] == "master"
    assert all(v["cursor"] == 2400 and not v["virtual"] for v in unchanged["voices"])
    reset = at(a, 2)
    assert reset["snapshot"]["id"] == "normal" and reset["voice_budget"] == 16
    assert reset["voices"] == at(b, 2)["voices"] and reset["volume"] == 1
    assert at(a, 1)["volume"] == 0 and at(b, 1)["volume"] == 1
    return dict(offline_pcm=render["pcm_digest"], blocks=[113, 2048], snapshot=render["snapshot"]["id"],
                snapshot_sample=render["snapshot_sample"], route=changed["buses"]["world"]["to"],
                remaining_frames=[changed["buses"]["effects"]["remaining"], resumed["buses"]["effects"]["remaining"]],
                rollback_cases=len(invalid) + 1, continuous_split_restore_equal=True, reset_cursor=reset["voices"][0]["cursor"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    args = parser.parse_args()
    game = args.game.resolve()
    test = game.with_name("m10_audio_test" + game.suffix)
    audio = json.loads(subprocess.check_output([test], timeout=90))
    quest = json.loads(subprocess.check_output([test, "--quest"], timeout=300))
    assert quest["null_digest"] == quest["mixed_digest"] and quest["nonzero_values"] > 0
    with tempfile.TemporaryDirectory(prefix="m10-audio-") as directory:
        baseline = check(game, Path(directory))
        assert baseline["pcm"] == "8468ebc2577370f696be0e9a82326cb4338722903af235774113459c83c24b57"
        worlds = verify(game, Path(directory))
    print(json.dumps(dict(device="not_tested", output="in_memory", baseline=baseline, quest=quest,
                          simultaneous=audio["AUD-03"]["simultaneous"], worlds=worlds), indent=2))


if __name__ == "__main__":
    main()
