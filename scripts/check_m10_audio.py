"""只測試指定原生建置，在暫存工作目錄驗證音訊操作與 WAV。"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import uuid
import wave


def check(game: Path, root: Path):
    def run(verb, params=None, error=None, **fields):
        packet = dict(protocol="1.0", request_id=str(uuid.uuid4()), targets=["harbor"],
                      operation=f"game.audio.{verb}", parameters=params or {}, **fields)
        result = subprocess.run([game, "--root", root], input=json.dumps(packet) + "\n",
                                capture_output=True, text=True, encoding="utf-8", timeout=90)
        reply = json.loads(result.stdout)
        if error:
            assert reply["error"]["code"] == error, reply
            return
        assert reply["success"] and result.returncode == 0, reply
        return reply["result"]["items"][0]

    baseline = run("read")
    assert baseline["revision"] == "builtin"
    spec = dict(start_tick=0, end_tick=4, events=[
        dict(tick=1, event_id="e", cue_id="pulse", position_m=[0, 1, 0])])
    first = run("render", dict(spec, block_frames=127))
    second = run("preview", dict(spec, block_frames=1024))
    assert first["pcm_digest"] == second["pcm_digest"]
    assert first["first_nonzero_frame"] == 800 and first["frames"] == 3200
    with wave.open(first["path"], "rb") as audio:
        assert (audio.getnchannels(), audio.getframerate(), audio.getnframes()) == (2, 48000, 3200)
        assert hashlib.sha256(audio.readframes(3200)).hexdigest() == first["pcm_digest"]
    crop = run("preview", dict(spec, start_tick=1))
    assert crop["first_nonzero_frame"] == 0 and crop["frames"] == 2400
    repeated = run("preview", dict(spec, events=spec["events"] * 2))
    assert repeated["pcm_digest"] == first["pcm_digest"]
    moved = dict(spec["events"][0], position_m=[0, -1, 0])
    run("preview", dict(spec, events=spec["events"] + [moved]), error="IDEMPOTENCY_CONFLICT")
    raw = io.BytesIO()
    with wave.open(raw, "wb") as clip:
        clip.setparams((1, 2, 24000, 0, "NONE", ""))
        clip.writeframes(b"\x00\x40" * 24)
    addition = dict(wav_hex=raw.getvalue().hex(), bus="effects", license="test-only")
    change = dict(changes=dict(cues=dict(probe=addition)))
    plan = run("plan", change, base_revision=baseline["revision"])
    stale = run("plan", {"changes": {"buses": {"ui": {"mute": True}}}})
    run("plan", {"changes": {"cues": {"pulse": {"begin": 1, "end": 1}}}}, error="INVALID_ARGUMENT")
    run("plan", {"changes": {"buses": {"ui": {"to": "ui"}}}}, error="INVALID_ARGUMENT")
    run("plan", {"changes": {"decoder": "missing"}}, error="CAPABILITY_UNAVAILABLE")
    run("plan", {"changes": {"cues": {"pulse": {"license": ""}}}}, error="INVALID_ARGUMENT")
    trial = run("preview", dict(plan_id=plan["plan_id"], end_tick=2,
                                events=[dict(event_id="test", cue_id="probe", tick=0)]))
    assert trial["first_nonzero_frame"] == 0 and run("read") == baseline
    applied = run("apply", {"plan_id": plan["plan_id"]})
    run("apply", {"plan_id": stale["plan_id"]}, error="REVISION_CONFLICT")
    assert run("read")["clips"]["probe"]["frames"] == 48
    assert run("read", {"revision": "builtin"}) == baseline
    return dict(revision=applied["revision"], pcm=first["pcm_digest"], frames=first["frames"],
                first=first["first_nonzero_frame"], device="not_tested")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("game", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="m10-audio-") as directory:
        print(json.dumps(check(args.game.resolve(), Path(directory))))
