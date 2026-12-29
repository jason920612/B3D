"""Run or replay a rainy dock mission using the player inside a pinned offline ZIP."""
from argparse import ArgumentParser
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from m20_verify_offline import require, verify


def compare(root, summary, players):
    runs = {}
    reference = None
    for system, other in (("windows", "linux"), ("linux", "windows")):
        recording = json.loads((root / system / "result.json").read_bytes())
        replay = json.loads((root / ("to-" + other) / "result.json").read_bytes())
        raw = (root / system / "rainy.jsonl").read_bytes()
        require(recording["platform"] == system + "-x64" and recording["replayed"] is False
                and recording["player_sha256"] == players[recording["platform"]]
                and recording["stage"] == "completed" and recording["returned"] is True
                and recording["beacon"] is True and recording["rewards"] == 1
                and recording["dock_enabled"] is True and recording["weather"] == "rain"
                and recording["archive_sha256"] == summary["archive_sha256"]
                and recording["release_id"] == summary["release_id"]
                and recording["trace_sha256"] == sha256(raw).hexdigest(), "recording mismatch")
        require(replay == dict(recording, platform=other + "-x64", replayed=True,
                               recorded_on=recording["platform"], player_sha256=replay["player_sha256"]),
                "playback mismatch")
        frames = iter(raw.splitlines())
        require(json.loads(next(frames))["format"] == "island.trace.1", "wrong format")
        digests = []
        for tick, line in enumerate(frames, 1):
            frame = json.loads(line)
            require(frame["tick"] == frame["observation"]["tick"] == tick, "missing tick")
            digests.append(frame["digest"])
        require(len(digests) == recording["tick"] and digests[-1] == recording["digest"], "truncated trace")
        require(reference is None or reference == digests, "different per-tick state digests")
        reference = digests
        runs[system] = dict(record=recording, replay=replay)
    for system, other in (("windows", "linux"), ("linux", "windows")):
        require(runs[system]["record"]["player_sha256"] == runs[other]["replay"]["player_sha256"],
                "different player used for playback")
    return dict(matching_ticks=len(reference), runs=runs)


def run(args):
    require(not (args.compare and args.replay), "choose compare or replay")
    platform = "windows-x64" if os.name == "nt" else "linux-x64"
    summary = verify(args.archive, args.sha256)
    release = summary["release_id"]
    prefix = f"dist/B3D-M20-preview-{release[:8]}/"
    with ZipFile(args.archive) as outer:
        index = outer.read(prefix + "index.json")
        require(sha256(index).hexdigest() == summary["index_sha256"], "index changed")
        if args.compare:
            players = {p["platform"]: p["artifact_id"] for p in json.loads(index)["packages"]
                       if p["product"] == "player"}
            result = compare(args.compare, summary, players)
            with args.output.open("x", encoding="utf8", newline="\n") as stream:
                print(json.dumps(result, indent=2), file=stream)
            return
        record, = (p for p in json.loads(index)["packages"]
                   if p["product"] == "player" and p["platform"] == platform)
        package = outer.read(prefix + record["filename"])
        require(sha256(package).hexdigest() == record["artifact_id"], "player changed")
    with TemporaryDirectory(prefix="B3D dock ") as temp:
        root = Path(temp)
        if os.name == "nt":
            with ZipFile(io.BytesIO(package)) as archive:
                archive.extractall(root)
            player = root / "b3d-player.exe"
        else:
            with tarfile.open(fileobj=io.BytesIO(package), mode="r:gz") as archive:
                archive.extractall(root, filter="data")
            player = root / "b3d-player"
        trace = root / "rainy.jsonl"
        if args.replay:
            source = json.loads((args.replay / "result.json").read_bytes())
            require(source["release_id"] == release and source["archive_sha256"] == summary["archive_sha256"]
                    and source["platform"] != platform and source["replayed"] is False, "wrong recording")
            raw = (args.replay / trace.name).read_bytes()
            require(sha256(raw).hexdigest() == source["trace_sha256"], "recording changed")
            trace.write_bytes(raw)
            options = ["--replay", trace.name]
        else:
            options = ["--dock", "--dock-measure", "--trace", trace.name]
        result = json.loads(subprocess.check_output([player, "--headless", *options], cwd=root, timeout=300))
        obs = result["observation"]
        mission = {k: obs[k] for k in ("stage", "returned", "rewards", "beacon", "dock_enabled", "weather")}
        require(mission == dict(stage="completed", returned=True, rewards=1, beacon=True,
                                dock_enabled=True, weather="rain"), "dock mission incomplete")
        require(result["replayed"] is bool(args.replay), "wrong playback mode")
        data = trace.read_bytes()
        evidence = dict(platform=platform, player_sha256=record["artifact_id"], release_id=release,
                        archive_sha256=summary["archive_sha256"], trace_sha256=sha256(data).hexdigest(),
                        tick=result["tick"], digest=result["digest"], replayed=result["replayed"], **mission)
        if args.replay:
            require(all(evidence[k] == source[k] for k in ("tick", "digest", "trace_sha256")),
                    "cross-platform replay diverged")
            evidence["recorded_on"] = source["platform"]
        args.output.mkdir(parents=True, exist_ok=False)
        if not args.replay:
            (args.output / trace.name).write_bytes(data)
        (args.output / "result.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf8")
        print(json.dumps(evidence))


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--replay", type=Path, help="Recording directory from the other platform")
    parser.add_argument("--compare", type=Path, help="Parent of windows, linux, to-windows and to-linux runs")
    run(parser.parse_args())
