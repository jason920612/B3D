"""Compile two different world assets with the CLI next to this file."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import mkdtemp
from uuid import uuid4


HERE = Path(__file__).resolve().parent
CLI = HERE / ("b3d.exe" if sys.platform == "win32" else "b3d")
SCENES = {
    "quay-light": ("lamp-model", "street_lamp.gltf"),
    "hill-entry": ("door-model", "tower_door.gltf"),
}


def call(*args, packets=()):
    data = b"".join(json.dumps(p).encode() + b"\n" for p in packets)
    process = subprocess.run([CLI, *args, "--json"], input=data, capture_output=True, timeout=180)
    if process.returncode:
        raise RuntimeError((process.stdout or process.stderr).decode("utf8", "replace"))
    replies = [json.loads(line) for line in process.stdout.splitlines()]
    if len(replies) != (len(packets) or 1) or not all(r["success"] for r in replies):
        raise RuntimeError(replies)
    if packets and [r["request_id"] for r in replies] != [p["request_id"] for p in packets]:
        raise RuntimeError("Mismatched request IDs")
    return [r["result"] for r in replies]


def run():
    workspace = Path(mkdtemp(prefix="jetty-")).resolve()
    print(f"workspace = {workspace}", file=sys.stderr)
    call("workspace", "init", "jetty", "--path", workspace)

    def asset(action, targets, **parameters):
        keys = {"idempotency_key": uuid4().hex} if action in {"import", "compile"} else {}
        return dict(protocol="1.0", operation="game.asset." + action,
                    request_id=uuid4().hex, workspace=str(workspace), branch="main",
                    targets=targets, parameters=parameters, options=keys)

    imports = [asset("import", [name], format="gltf", portable=True, authorized=True,
                     path=str(HERE / "editor/game/editor" / filename))
               for name, filename in SCENES.values()]
    results = call("execute", "--stream", packets=imports)
    sources = {}
    for world, result in zip(SCENES, results):
        row, = result["items"]
        sources[world] = [dict(asset_id=SCENES[world][0], revision=row["revision"])]

    request = asset("compile", list(SCENES), sources_by_world=sources, workers=2,
                    portable=True, release=True, quality="base")
    batch, = call("execute", "--stdin", packets=[request])
    if batch["metrics"] != {"workers": 2, "succeeded": 2, "failed": 0}:
        raise RuntimeError(batch)
    rows = batch["items"]
    if ([r["target"] for r in rows] != list(SCENES) or not all(r["published"] for r in rows)
            or len({r["manifest_digest"] for r in rows}) != 2):
        raise RuntimeError("Expected two distinct published worlds")
    checks = [asset("verify", [r["target"]], manifest_digest=r["manifest_digest"]) for r in rows]
    worlds = {}
    for row, reply, imported in zip(rows, call("execute", "--stream", packets=checks), results):
        item, = reply["items"]
        world = row["target"]
        if (not item["verified"] or item["target"] != world or item["meshes"] < 1
                or item["manifest_digest"] != row["manifest_digest"]
                or item["nodes"] != len(imported["items"][0]["entities"])):
            raise RuntimeError(item)
        worlds[world] = dict(source=sources[world][0], manifest_digest=item["manifest_digest"],
                             nodes=item["nodes"], meshes=item["meshes"], verified=True)
    return dict(workspace=str(workspace), branch="main", metrics=batch["metrics"], worlds=worlds)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
