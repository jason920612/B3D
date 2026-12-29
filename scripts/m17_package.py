"""在全新解壓的 M20 編輯器中核對 M17 原生案例和包內公開 CLI。"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import shlex
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS.parent))
from b3d.m20_stage import stage
from m17_coupling import BASE
from m17_debris import balls, impulse, load
from m17_fender import spec

SYSTEM = "windows" if os.name == "nt" else "linux"
PLATFORM = SYSTEM + "-x64"
HOST = ".runtime/game/build/b3d-game.exe"
CASES = {f"M17-A{i:02}" for i in range(1, 9)} | {"M17-A04-tetra", "M17-A06-coupling"}


def check(ok, label):
    if not ok:
        raise RuntimeError(label)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, data):
    with path.open("x", encoding="utf8", newline="\n") as file:
        json.dump(data, file, indent=2, ensure_ascii=False, allow_nan=False)
        file.write("\n")


def read(path):
    return json.loads(path.read_bytes())


# Only the package being tested supplies the parser, schema and native dispatch table.
EXAMPLES = """
import json, shlex
from pathlib import Path
from b3d import game
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from b3d.game_commands_m17 import COMMANDS
root = Path.cwd().resolve()
if not Path(game.__file__).resolve().is_relative_to(root):
    raise RuntimeError(game.__file__)
out = {}
for name in COMMANDS:
    if game.runtime_binary(name).resolve() != (root / '.runtime/game/build/b3d-game.exe').resolve():
        raise RuntimeError(name)
    item = example(name)
    req = parse_flags(shlex.split(item['cli'])[1:-1], 'example')
    validate(req)
    if req != item['request']:
        raise RuntimeError(item)
    out[name] = item
print(json.dumps(out))
"""


def packaged_cli(editor, workspace, evidence, corner):
    python = editor/"python/python.exe" if os.name == "nt" else Path(sys.executable)
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("PYTHON")}
    env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
    log = evidence/"cli.jsonl"
    count = 0

    def execute(argv, invalid=False):
        nonlocal count
        command = [str(python), "-X", "utf8", "-B", "-s", *map(str, argv)]
        proc = subprocess.run(command, cwd=editor, capture_output=True, timeout=120,
                              env=env, stdin=subprocess.DEVNULL)
        record = dict(argv=command, code=proc.returncode, stderr=proc.stderr.decode("utf8", "replace"),
                      stdout=proc.stdout.decode("utf8", "replace"))
        with log.open("a", encoding="utf8") as stream:
            print(json.dumps(record, ensure_ascii=False), file=stream)
        check((proc.returncode != 0) == invalid, (command, str(record)[-600:]))
        count += 1
        return json.loads(proc.stdout)

    def call(*args, invalid=False):
        packet = execute(["-m", "b3d", *args, "--workspace", workspace, "--json"], invalid)
        if invalid:
            check(packet["error"]["code"] == "INVALID_ARGUMENT", packet)
            return
        check(packet["success"], packet)
        return packet["result"]["items"]

    examples = execute(["-c", EXAMPLES])
    operations = ["configure", "trigger", "step", "restore", "inspect"]
    check(set(examples) == {"game.effects."+op for op in operations}, "M17 example set")
    init = execute(["-m", "b3d", "workspace", "init", "碼頭支線", "--path", workspace, "--json"])
    check(init["success"], init)
    worlds = call("game", "runtime", "create", "coast", "left", "right", "pier", "barrier",
                  "--fixture", "counter")
    ids = [row["instance_id"] for row in worlds]
    check(len(set(ids)) == 5, "isolated worlds")
    demo, left, right, fender, gate = ids
    for op in operations:
        args = shlex.split(examples["game.effects."+op]["cli"])[1:-1]
        args[args.index("run-a")] = demo
        result = call(*args)[0]
        if op == "step":
            original = result["digest"]

    def effects(*args, invalid=False):
        return call("game", "effects", *args, invalid=invalid)

    check(effects("step", demo, "--steps", 1)[0]["digest"] == original, "restore")
    state = effects("inspect", demo, "--system-id", "gate")[0]["state"]
    check(state["systems"]["gate"]["geometry_version"] == 2, "gate geometry")
    for pair in (("--unknown", "x"), ("--limit", 65)):
        effects("inspect", demo, *pair, invalid=True)

    def configure(config, *targets):
        effects("configure", *targets, "--tick", 0, "--systems", json.dumps([config]))

    def trigger(target, key, payload):
        return effects("trigger", target, "--tick", 1, "--system-id", key, "--entity-id", key,
                       "--kind", "load", "--source", "test", "--sequence", 1,
                       "--payload", json.dumps(payload))[0]

    configure(BASE, left, right)
    trigger(left, "tank", {"force_z_n": 80})
    check(trigger(left, "tank", {"force_z_n": 80})["duplicate"], "deduplication")
    first = effects("step", left, right, "--steps", 1)
    states = [r["state"]["systems"]["tank"] for r in effects(
        "inspect", left, right, "--system-id", "tank", "--fields", '["exchange","level_m","buoy_z_m"]')]
    a, b = states
    check([v["exchange"]["applied_force_n"] for v in states] == [80, 0] and
          a["buoy_z_m"] > b["buoy_z_m"] and a["level_m"] < b["level_m"], "load isolation")
    effects("restore", left, right, "--tick", 0)
    replay = effects("step", left, right, "--steps", 1)
    check([v["digest"] for v in first] == [v["digest"] for v in replay], "two-world replay")

    configure(spec(1), fender)
    trigger(fender, "fender", dict(node=7, force=[0, 0, -20], duration=30))
    actual = effects("step", fender, "--steps", 30)[0]["digest"]
    check(actual == corner == effects("inspect", fender)[0]["state"]["digest"], "fender CLI")
    configure(balls(span=.5, restitution=1), gate)
    trigger(gate, "gate", load(10, impulse("left", 1), impulse("right", -1))["payload"])
    effects("step", gate, "--steps", 1)
    event, = effects("inspect", gate)[0]["state"]["systems"]["gate"]["debris_world"]["events"]
    check(event["kind"] == "contact.persist" and math.isclose(event["normal_impulse_ns"], 1,
          abs_tol=1e-7), "persistent fracture contact")
    return dict(calls=count, examples=operations, worlds=len(ids), invalid_arguments=2,
                fender_tick30=actual, applied_force_n=[a["exchange"]["applied_force_n"],
                b["exchange"]["applied_force_n"]], initial_contact=event["kind"],
                log_sha256=digest(log), python_sha256=digest(python))


def native(host, evidence, temp):
    for name, args in (
        ("accept", ["--out", temp/"accept", "--only", "fracture", "deform", "liquid", "route",
                    "visual", "coupling", "fender"]),
        ("debris", ["--output", temp/"debris"]),
    ):
        cmd = [sys.executable, "-E", "-B", "-X", "utf8", SCRIPTS/f"m17_{name}.py", "--exe", host, *args]
        with (evidence/f"{name}.log").open("xb") as log:
            try:
                subprocess.run(cmd, cwd=temp, stdout=log, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, check=True, timeout=1800)
            finally:
                if (temp/name).is_dir():
                    shutil.copytree(temp/name, evidence/name, ignore=shutil.ignore_patterns("runtime"))
    tests, pieces = (read(evidence/name/"report.json") for name in ("accept", "debris"))
    check(tests["version"] == pieces["exe_sha256"] == digest(host), "native host")
    check(not tests["failures"] and pieces["passed"] and pieces["cpu"] == pieces["audit"], "checks")
    for backend in ("cpu", "audit"):
        report = tests[backend]
        check(CASES.issubset(report) and report["M17-A07"]["steps_equal"] == 120, "M17 coverage")
        check(report["M17-A08"]["digest"] == report["M17-A08"]["bare_digest"], "visual isolation")
    return tests["cpu"], pieces["cpu"]


@contextmanager
def staging_directory():
    # Nested effect digests add 220+ characters. Keep the Windows scratch root
    # short enough for hosts without long-path support in their Python runtime.
    if os.name == "nt":
        parent = SCRIPTS.parent/".runtime"
        parent.mkdir(exist_ok=True)
        check(len(str(parent.resolve())) <= 22, "Use a shorter Windows project path")
        temp = TemporaryDirectory(prefix="m-", dir=parent)
    else:
        temp = TemporaryDirectory(prefix="b3d-m17-")
    try:
        yield Path(temp.name).resolve()
    finally:
        # The Windows --host process reuses each data root until 5 s idle.
        # Wait for final workspace writes before traversing its directory tree.
        if os.name == "nt":
            time.sleep(6)
        deadline = time.monotonic() + 45
        while True:
            try:
                temp.cleanup()
                break
            except OSError as exc:
                if os.name != "nt" or exc.winerror not in (5, 32, 145) or time.monotonic() >= deadline:
                    raise
                time.sleep(.5)


def run(index, pin, out):
    check(digest(index) == pin, "trusted index")
    data = read(index)
    row, = [r for r in data["packages"] if r["product"] == "editor" and r["platform"] == PLATFORM]
    check(data["external_distribution"] is False and row["external_distribution"] is False, "local scope")
    out.mkdir(parents=True)
    with staging_directory() as temp:
        editor = temp/"editor"
        inputs = index, pin, row, index.parent/row["filename"], editor
        identity = stage(*inputs)
        host = editor/HOST
        check(identity["release_id"] == data["release_id"] and host.is_file(), "editor")
        results, debris = native(host, out, temp)
        cli = packaged_cli(editor, temp/"ws", out, results["corner_tick30"])
        check(stage(*inputs) == identity, "package changed")
        report = dict(passed=True, release_id=identity["release_id"], index_sha256=pin,
                      platform=PLATFORM, system=platform.platform(), artifact_id=row["artifact_id"],
                      manifest_sha256=row["manifest_digest"], executable_sha256=digest(host), cli=cli,
                      backends=["cpu", "audit"], cases=sorted(CASES), debris=sorted(debris),
                      steps_equal=results["M17-A07"]["steps_equal"],
                      coupling=results["M17-A06-coupling"]["driven"],
                      plate_height_m=results["M17-A04-tetra"]["plate"]["final_height_m"],
                      plate_volume_error=results["M17-A04-tetra"]["plate"]["max_relative_volume_error"],
                      a08_binding_m=results["M17-A08"]["max_binding_error_m"],
                      evidence={str(p.relative_to(out).as_posix()): digest(p)
                                for p in sorted(out.rglob("*")) if p.is_file()})
        save(out/"summary.json", report)
    print(PLATFORM, report["release_id"], digest(out/"summary.json"))


def summarize(index, pin, roots, output):
    """核對兩端所保留的證據及來源包後產生短摘要。"""
    from b3d.m20_archive import verify
    data = read(index)
    check(digest(index) == pin and data["external_distribution"] is False, "local index")
    reports = {}
    for base in roots:
        summary = read(base/"summary.json")
        platform_id = summary["platform"]
        row, = [r for r in data["packages"] if r["product"] == "editor" and r["platform"] == platform_id]
        manifest = verify(index.parent/row["filename"], row)
        native_host, = [f for f in manifest["files"] if f["path"] == HOST]
        check(summary["index_sha256"] == pin and summary["release_id"] == data["release_id"]
              and summary["artifact_id"] == row["artifact_id"] and summary["passed"]
              and summary["manifest_sha256"] == row["manifest_digest"]
              and summary["executable_sha256"] == native_host["sha256"], "package identity")
        tracked = summary.pop("evidence")
        check({"accept/report.json", "debris/report.json", "cli.jsonl"}.issubset(tracked), "reports")
        for file, sha in tracked.items():
            path = (base/file).resolve()
            check(path.is_relative_to(base) and digest(path) == sha, file)
        report = read(base/"accept/report.json")
        debris = read(base/"debris/report.json")
        check(report["version"] == debris["exe_sha256"] == native_host["sha256"]
              and not report["failures"] and debris["passed"], "native evidence")
        for backend in ("cpu", "audit"):
            check(CASES.issubset(report[backend]) and sorted(debris[backend]) == summary["debris"]
                  and report[backend]["M17-A07"]["steps_equal"] == 120, "coverage")
        check(summary["cases"] == sorted(CASES) and summary["backends"] == ["cpu", "audit"]
              and summary["cli"]["log_sha256"] == tracked["cli.jsonl"]
              and summary["cli"]["fender_tick30"] == report["cpu"]["corner_tick30"]
              and summary["coupling"] == report["cpu"]["M17-A06-coupling"]["driven"]
              and summary["plate_height_m"] == report["cpu"]["M17-A04-tetra"]["plate"]["final_height_m"],
              "summary")
        summary.update(files=len(tracked), summary_sha256=digest(base/"summary.json"))
        reports[platform_id] = summary
    check(set(reports) == {"windows-x64", "linux-x64"}, "one report per platform")
    merged = dict(scope="local Windows and WSL, editor CPU and audit; no standalone player or GPU",
                  release_id=data["release_id"], index_sha256=pin, reports=reports)
    if output.exists():
        check(read(output) == merged, "summary mismatch")
    else:
        save(output, merged)
    print(output, digest(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--summarize", nargs=2, type=Path, metavar=("WINDOWS", "LINUX"))
    params = parser.parse_args()
    if params.summarize:
        summarize(params.index.resolve(), params.index_sha256.lower(),
                  [p.resolve() for p in params.summarize], params.output.resolve())
    else:
        run(params.index.resolve(), params.index_sha256.lower(), params.output.resolve())
