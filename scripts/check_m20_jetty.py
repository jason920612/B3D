"""Run the Jetty development editor's own CLI and native host in fresh workspaces."""
import argparse
from hashlib import file_digest, sha256
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4


WINDOWS = os.name == "nt"
PLATFORM = "windows-x64" if WINDOWS else "linux-x64"
PINS = {
    "windows-x64": "14e81de9b608fbef1b2a36d9c414d6a5b1a3c4fb8178830fb9678e41b6529c4c",
    "linux-x64": "a2fded0810d1b50b14bb3a25c0386323d77e2c1af33f8b4f1fc162edec09fe6d",
}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def hash_json(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def snapshot(editor):
    paths = {}
    for file in sorted(editor.rglob("*")):
        check(not file.is_symlink(), file.name)
        if file.is_file():
            paths[file.relative_to(editor).as_posix()] = digest(file)
    return paths


class Authoring:
    def __init__(self, editor, workspace):
        self.folder = editor
        self.home = workspace
        self.python = editor / "python/python.exe" if WINDOWS else Path(sys.executable)
        self.root = workspace / ".b3d/game" / sha256(b"main").hexdigest()
        self.calls = 0

    def cli(self, *args, packet=None, reject=False):
        self.calls += 1
        proc = subprocess.run([self.python, "-B", "-E", "-s", "-X", "utf8", "-m", "b3d", *args, "--json"],
                              cwd=self.folder, capture_output=True, timeout=180,
                              input=json.dumps(packet, allow_nan=False).encode() if packet else b"",
                              env=dict(os.environ, B3D_BLENDER="."))
        check(proc.stdout, proc.stderr.decode(errors="replace"))
        reply = json.loads(proc.stdout)
        if packet:
            check(reply["request_id"] == packet["request_id"], "Request mismatch")
        if reject:
            check(proc.returncode and not reply["success"] and
                  reply["error"]["code"] == "CAPABILITY_UNAVAILABLE", reply)
            return reply["error"]["code"]
        check(proc.returncode == 0 and reply["success"], reply)
        return reply["result"]

    def execute(self, op, names, params, *, reject=False):
        return self.cli("execute", "--stdin", packet=dict(
            protocol="1.0", request_id=uuid4().hex, operation=op, targets=names, branch="main",
            workspace=str(self.home), parameters=params,
            options={} if op == "game.crowd.steer" else {"idempotency_key": uuid4().hex}),
            reject=reject)


def score(cli, library_sha):
    agents = [dict(entity_id="walker", position_m=[0, 0, 0], velocity_mps=[4, 0, 0],
                   desired_mps=[4, 0, 0], acceleration_mps2=240, turn_radps=190),
              dict(entity_id="van", kind="vehicle", position_m=[1.5, .7, 0])]
    names = ["west", "east"]
    op = "game.crowd.steer"
    rows = []

    def records():
        return {name: digest(cli.root / "npc/instances" / (sha256(name.encode()).hexdigest() + ".json"))
                for name in names}

    def run(targets, tick, chosen=None):
        params = dict(tick=tick, agents=agents[::-1] if tick == 3 else agents)
        if chosen:
            params["steer_module"] = chosen
            if chosen == "clearance.v1":
                params["steer_module_sha256"] = PINS[PLATFORM]
        items = cli.execute(op, targets, params)["items"]
        check(sorted(x["target"] for x in items) == sorted(targets), items)
        for item in items:
            external = item["target"] == "west" and tick in (2, 3)
            policy = "clearance.v1" if external else "sample.v1"
            reg = item["registration"]
            check(item["tick"] == tick and item["steer_module"] == reg["module_id"] == policy, item)
            if external:
                check(reg["implementation"] == "linked" and reg["platform"] == PLATFORM
                      and reg["digest"] == PINS[PLATFORM] and reg["binary_sha256"] == library_sha, reg)
            by_id = {agent["entity_id"]: agent["velocity_mps"] for agent in item["items"]}
            check(by_id["van"] == [0, 0, 0], by_id)
            v = by_id["walker"]
            if external:
                check(v[0] > 0 and v[1] < 0 and not v[2] and math.hypot(*v) <= 4.000001, by_id)
            else:
                check(v == [4, 0, 0], by_id)
            rows.append(dict(tick=tick, target=item["target"], policy=policy, velocity_mps=v))
        return {x["target"]: {k: v for k, v in x.items() if k not in ("tick", "target")} for x in items}

    first = run(names, 1)
    saved = records()
    candidate = run(["west"], 2, "clearance.v1")
    active = records()
    check(active["east"] == saved["east"] and active["west"] != saved["west"], "instance isolation")
    other = PINS["linux-x64" if WINDOWS else "windows-x64"]
    error = cli.execute(op, ["west"], dict(tick=3, agents=agents, steer_module="clearance.v1",
                                          steer_module_sha256=other), reject=True)
    check(active == records(), "bad version changed persistent state")
    run(["east"], 2)
    again = run(names, 3)
    check(candidate["west"] == again["west"] and first["east"] == again["east"], "implicit lock")
    check(run(names, 4, "sample.v1") == first, "failed to restore built-in steering")
    return dict(registration=candidate["west"]["registration"], steps=rows,
                baseline_records=saved, rejected_pin=other, error=error, records_at_rejection=active,
                rejection_preserved_both=True, resumed_from_lock=True, restored_builtin=True)


def render(cli):
    names = ["coast", "city"]
    worlds = cli.execute("game.runtime.create", names, dict(fixture="counter", seed=7))["items"]
    views = []
    for name, item, cells in zip(names, worlds, ([-1, -1, 0], [0, 0, 0]), strict=True):
        route = dict(cell_width_m=256, source_cell=["0"] * 3,
                     origin_cells=[[str(x), "0", "0"] for x in cells])
        views.append(dict(world_id=name, instance_id=item["instance_id"], tick=0,
                          camera_id="main", rebase=route))
    params = dict(width=32, height=24, seed=7, views=views,
                  camera_path=[dict(position=[x, -24, 16.8], target=[x, 0, 2.8]) for x in (-.25, -.125, .125)],
                  temporal=dict(jitter=False, gi=False, reflection_rays=0))
    result = cli.execute("game.render.stream", names, params)
    check(result["task_id"] and len(result["items"]) == 2, "dual-view job")
    rows = {}
    for name, item in zip(names, result["items"], strict=True):
        check(item["status"] == "completed" and item["backend"] == "cpu_bvh", item)
        frames = []
        for i, frame in enumerate(item["frames"]):
            artifact = Path(frame["artifact"]).resolve()
            check(artifact.is_relative_to(cli.root), "frame outside workspace")
            data = json.loads(artifact.read_bytes())
            view = data["metadata"]["view"]
            expected = "initial" if i == 0 else "origin_changed" if name == "coast" and i == 2 else ""
            check(view["world_id"] == name and data["history_reset"] == expected and
                  bool(data["reused_pixels"]) == (not expected) and len(data["rgb"]) == 768 and
                  max(data["depth"]) > 0, "history or frame mismatch")
            frames.append(dict(reset=expected, reused_pixels=data["reused_pixels"], rgb_sha256=hash_json(data["rgb"])))
        check(len(frames) == 3, "frame count")
        rows[name] = frames
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--editor", type=Path, required=True)
    parser.add_argument("--library-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True, help="New private directory for logs and report.json")
    args = parser.parse_args()
    folder = args.editor.resolve(strict=True)
    check(not args.output.resolve().is_relative_to(folder), "choose new external output")
    args.output.mkdir(mode=0o700, parents=True)
    host = folder / ".runtime/game/build/b3d-game.exe"
    before = snapshot(folder)
    workspace = args.output.resolve() / "world"
    cli = Authoring(folder, workspace)
    schemas = {}
    for op in ("game.crowd.steer", "game.npc.step", "game.render.stream"):
        fields = cli.cli("schema", op)["parameters"]["properties"]
        if op == "game.render.stream":
            check("rebase" in fields["views"]["items"]["properties"], op)
        else:
            check("steer_module_sha256" in fields, op)
        schemas[op] = hash_json(fields)
    cli.cli("workspace", "init", "jetty", "--path", str(workspace))
    steering = score(cli, args.library_sha256)
    print("steering passed", flush=True)
    frames = render(cli)
    print("dual-view authoring passed", flush=True)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from check_m20_jetty_stream import check_stream
    native = check_stream(host, args.output / "native")
    report = dict(schema="b3d.jetty.editor-check.1", platform=PLATFORM, files=len(before),
                  tree_sha256=hash_json(before), host_sha256=digest(host), schemas=schemas,
                  authoring_calls=cli.calls, steering=steering, authoring_frames=frames, native=native)
    check(before == snapshot(folder), "editor changed during test")
    output = args.output / "report.json"
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print("passed", PLATFORM, digest(output))


if __name__ == "__main__":
    main()
