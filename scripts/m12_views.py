"""Build a fixed route once, then run cold native camera processes on that revision."""
from argparse import ArgumentParser
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from m12_stream import Trial


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, default=Path(".runtime/game/build"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, choices=range(1, 4), default=3)
    parser.add_argument("--frames", type=int, default=9000)
    parser.add_argument("--prepare", action="store_true", help="Prepare a new snapshot only")
    parser.add_argument("--reuse", action="store_true", help="Use an existing prepared snapshot")
    args = parser.parse_args()
    if args.prepare and args.reuse:
        parser.error("choose prepare or reuse")
    folder = args.output.resolve()
    host = args.build.resolve() / "b3d-game.exe"
    runner = args.build.resolve() / "b3d-stream-views.exe"
    if not 2 <= args.frames <= 9000:
        parser.error("choose 2..9000 frames")
    if not args.reuse:
        trial = Trial(host, folder)
        trial.world = "coastal-full"
        revision = trial.build(region=[-32, -32, 31, 31])
        meta = dict(revision=revision, host=hashlib.sha256(host.read_bytes()).hexdigest(), world=trial.world)
        (folder/"snapshot.json").write_text(json.dumps(meta), encoding="utf8")
        print("prepared", revision, flush=True)
    else:
        meta = json.loads((folder/"snapshot.json").read_bytes())
        if meta["host"] != hashlib.sha256(host.read_bytes()).hexdigest():
            raise ValueError("changed world host")
    if args.prepare:
        return 0
    count = args.frames
    root = folder / "artifacts"
    paths = [folder/f"run-{i}" for i in (range(1, args.rounds+1) if count == 9000 else [0])]
    binary = hashlib.sha256(runner.read_bytes()).hexdigest()
    for out in paths:
        if out.exists() or binary != hashlib.sha256(runner.read_bytes()).hexdigest():
            raise ValueError("use fresh output and immutable binaries")
        request = dict(protocol="1.0", request_id=os.urandom(16).hex(), operation="game.runtime.create",
                       targets=[meta["world"]], parameters=dict(fixture="counter", seed=42))
        reply = json.loads(subprocess.check_output([host, "--root", root],
                                                   input=(json.dumps(request)+"\n").encode()))
        instance = reply["result"]["items"][0]["instance_id"]
        print(out.name, instance, flush=True)
        subprocess.run([runner, root, instance, out, str(count)], check=True)
        if json.loads((out/"result.json").read_bytes())["revision"] != meta["revision"]:
            raise ValueError("route snapshot differs")
        (out/"provenance.json").write_text(json.dumps(dict(meta, runner=binary, instance=instance)),
                                          encoding="utf8")
    report = folder/("report.json" if count == 9000 else "short.json")
    return subprocess.call([sys.executable, "-B", Path(__file__).with_name("check_m12_views.py"),
                            *paths, "--workspace", root, "--frames", str(count), "--out", report])


if __name__ == "__main__":
    raise SystemExit(main())
