"""Exercise concurrent world subscriptions using only an extracted editor's public CLI."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


@contextmanager
def scratch(prefix):
    temp = tempfile.TemporaryDirectory(prefix=prefix)
    try:
        yield temp.name
    finally:
        # On Windows the editor host keeps its executable open until idle exit.
        deadline = time.monotonic() + 30
        while True:
            try:
                temp.cleanup()
                break
            except PermissionError:
                if os.name != "nt" or time.monotonic() >= deadline:
                    raise
                time.sleep(.25)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def exercise(cli, worlds):
    def call(operation, targets, **params):
        reply = cli.run(operation, targets, params)
        require(reply.get("success"), (operation, reply.get("error")))
        result = reply["result"]
        items = {i["instance_id"]: i for i in result["items"]}
        require(len(items) == len(result["items"]) == len(targets) and set(items) == set(targets),
                "incomplete world set")
        for name, item in items.items():
            require("error" not in item, (operation, name, item.get("error")))
        return result, items

    def one(verb, world, **params):
        return call("game.net." + verb, [world], **params)[1][world]

    server, started = call("game.net.start", worlds, listen="127.0.0.1:0")
    active = list(worlds)
    data, peers, streams = {}, {}, {}
    pool = ThreadPoolExecutor(len(worlds))
    try:
        require(server["server_pid"] > 0 and all(x["ready"] for x in started.values()), "not ready")
        for world in worlds:
            joined = one("join", world, caller="p1", role="player")
            require(joined["ready"], world)
            peer = dict(caller="p1", connection_id=joined["connection_id"],
                        authority_epoch=joined["authority_epoch"])
            peers[world] = peer
            total = 3 if world == worlds[0] else 6
            streams[world] = pool.submit(one, "stream", world, ticks=total, **peer)
        deadline = time.monotonic() + 60
        for world in worlds:
            while not one("inspect", world, fields=["streaming"], **peers[world]).get("streaming"):
                require(time.monotonic() < deadline and not streams[world].done(), "subscription missing")
                time.sleep(.05)

        # One owner publishes only to the first island. The other connections
        # have the same player name but must retain their own sequence numbers.
        first = worlds[0]
        queued = call("game.input.submit", [first], player_id="p1", input_seq=1, target_tick=1,
                      actions=[dict(action="interact", value=True)], **peers[first])[1][first]
        require(queued["status"] == "queued", "interaction not queued")
        for group, tick in (([first], 3), (worlds[1:], 6)):
            stepped = call("game.net.step", active, ticks=3)[1]
            require(all(item["tick"] == tick for item in stepped.values()), "world clock drift")
            if tick == 3:
                for w in worlds[1:]:
                    view = one("inspect", w, **peers[w])
                    require(view["tick"] == 3 and not view["verdicts"] and not streams[w].done(),
                            "interaction or completion escaped first world")
            for w in group:
                result = streams[w].result(timeout=45)
                view = one("inspect", w, resync=True, **peers[w])
                samples = result["samples"]
                require(result["instance_id"] == w and result["last_tick"] == tick == view["tick"]
                        and [s["tick"] for s in samples] == list(range(1, tick+1)), "stream gap")
                require(all(s["applied_tick"] == s["tick"] and s["applied_digest"] == s["server_digest"]
                            for s in samples), "replica mismatch")
                require(view["packet"]["visible_digest"] == samples[-1]["applied_digest"], "resync mismatch")
                verdicts = [v["status"] for v in view["verdicts"].values()]
                require(verdicts == (["applied"] if w == first else []), "wrong input owner")
                data[w] = dict(ticks=tick, verdicts=verdicts, digests=[s["applied_digest"] for s in samples])
            stop, saved = call("game.net.stop", group)
            active = [w for w in active if w not in group]
            require(stop["server_pid"] == server["server_pid"] and stop["shutdown"] == (not active)
                    and all(i["checkpoint"] for i in saved.values()), "wrong shutdown boundary")
    finally:
        try:
            if active:
                call("game.net.stop", active)
        finally:
            pool.shutdown(wait=True)
    return dict(worlds=data, shared_authority=True, shutdown=True)


def run(editor, count):
    sys.path.insert(0, str(editor))
    from game.editor.client import Client, ROOT
    require(ROOT == editor, "editor imports escaped package")
    require(count >= 2, "at least two worlds required")
    with scratch("b3d-fleet-") as tmp:
        workspace = Path(tmp) / "fleet"
        subprocess.run([sys.executable, "-B", "-m", "b3d", "workspace", "init", "fleet",
                        "--path", str(workspace), "--json"], cwd=editor, check=True, capture_output=True,
                       env={**os.environ, "PYTHONPATH":str(editor), "PYTHONDONTWRITEBYTECODE":"1"}, timeout=60)
        result = exercise(Client({"workspace": str(workspace)}), [f"island{i}" for i in range(count)])
    build = editor / ".runtime/game/build"
    for name, exe in (("host", "b3d-game.exe"), ("server", "b3d-server.exe" if os.name=="nt" else "b3d-server")):
        result[name + "_sha256"] = hashlib.sha256((build/exe).read_bytes()).hexdigest()
    return result


def run_package(index, pin, count):
    # Load the archive reader from this checkout, then run the probe with
    # isolated imports in a new process using only the extracted editor.
    import m19_authoring as kit
    platform = "windows-x64" if os.name == "nt" else "linux-x64"
    release = json.loads(kit.pinned(index, pin))
    files, modes, artifact = kit.read_editor(index, release, platform)
    exe = "b3d-server.exe" if os.name == "nt" else "b3d-server"
    server = files.get(".runtime/game/build/" + exe)
    require(server, "editor does not include a dedicated server")
    with scratch("b3d-worlds-") as tmp:
        root = Path(tmp)
        folder = root/"editor"
        for name, content in files.items():
            path = folder/name
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as stream:
                stream.write(content)
            if os.name != "nt":
                path.chmod(modes[name])
        python = folder/"python/python.exe" if os.name == "nt" else sys.executable
        output = root/"result.json"
        subprocess.run([python, "-I", "-B", Path(__file__).resolve(), folder, "--worlds", str(count),
                        "--output", output], check=True, cwd=root, stdout=subprocess.PIPE)
        result = json.loads(output.read_bytes())
        require(result["host_sha256"] == kit.digest(files[".runtime/game/build/b3d-game.exe"])
                and result["server_sha256"] == kit.digest(server), "binary mismatch")
        result.update(platform=platform, release_id=release["release_id"], index_sha256=pin,
                      editor_sha256=artifact)
        return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("editor", nargs="?", type=Path)
    parser.add_argument("--index", type=Path)
    parser.add_argument("--sha256", help="Trusted SHA-256 of the package index")
    parser.add_argument("--worlds", type=int, default=3)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    require(not args.output.exists(), "choose a new report")
    if args.index and args.sha256 and not args.editor:
        report = run_package(args.index.resolve(strict=True), args.sha256, args.worlds)
    elif args.editor and not args.index and not args.sha256:
        report = run(args.editor.resolve(strict=True), args.worlds)
    else:
        parser.error("provide an extracted editor or --index with --sha256")
    with args.output.open("x", encoding="utf8", newline="\n") as target:
        print(json.dumps(report, indent=2), file=target)
    print(args.output, len(report["worlds"]))
