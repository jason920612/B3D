"""用既有 Causeway 原生執行檔回讀新 M8 可攜資產，從 Windows 驅動兩端。"""
import argparse
from hashlib import sha256
from math import dist
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from tempfile import mkdtemp
from time import sleep
from uuid import uuid4

from m20_causeway_worlds import ROOT, RECIPE, gltf, check
from m20_runtime_trace import COMMANDS, SYSTEM, WINDOWS, parse_events
from b3d import m20
from b3d.m8_store import PORTABLE

BASE = ROOT / ".runtime/m20/causeway"
PIN = "551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727"
TOOLS = ROOT / ".runtime/m20/trace-tools"


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def save(path, obj):
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def compile_cli(out):
    workspace = out / "author"

    def cli(*args):
        argv = [sys.executable, "-B", "-X", "utf8", "-m", "b3d", *map(str, args), "--json"]
        proc = subprocess.run(argv, cwd=ROOT, capture_output=True, timeout=120)
        reply = json.loads(proc.stdout)
        with (out / "cli.jsonl").open("a", encoding="utf8") as log:
            log.write(json.dumps(dict(argv=argv, reply=reply)) + "\n")
        check(not proc.returncode and reply["success"], reply.get("error", "CLI failed"))
        return reply["result"]

    cli("workspace", "init", "portable", "--path", workspace)
    recipe = json.loads((ROOT / "examples/game/causeway.json").read_bytes())
    check(m20.digest(recipe) == RECIPE, "Causeway recipe changed")
    records = {}
    for name in ("gate", "lamp"):
        source = workspace / (name + ".gltf")
        source.write_bytes(gltf(recipe, name))
        common = ["--portable", "true", "--workspace", workspace]
        item, = cli("game", "asset", "import", name, "--path", source, "--format", "gltf",
                    "--authorized", "true", "--idempotency-key", uuid4().hex, *common)["items"]
        check(item["source_digest"] == sha(source) and not item["losses"], "import")
        sources = [dict(asset_id=name, revision=item["revision"])]
        row, = cli("game", "asset", "compile", name, "--sources", json.dumps(sources),
                   "--release", "true", "--package-path", out / name,
                   "--idempotency-key", uuid4().hex, *common)["items"]
        check(row["published"] and row["portable_sources"] != sources, "portable sources")
        records[name] = dict(world=name, source_sha256=sha(source), revision=row["manifest_digest"],
                             sources=row["portable_sources"])
    return records


def prepare(out, blend, pin):
    records = compile_cli(out)
    if blend:
        report = blend / "report.json"
        check(sha(report) == pin, "Blender input report")
        info = json.loads(report.read_bytes())
        for version in ("old", "updated"):
            key = "blend-" + version
            row = info[version]
            shutil.copytree(blend / version / "assets", out / key / "assets")
            records[key] = dict(world=info["world_id"], source_sha256=info["blend_sha256"],
                                revision=row["manifest_digest"], texture_sha256=row["texture_sha256"],
                                sources=row["portable_sources"])
        for key in ("texture_sha256", "revision", "sources"):
            check(records["blend-old"][key] != records["blend-updated"][key], "unchanged " + key)
    for key, item in records.items():
        assets = out / key / "assets"
        world = item["world"]
        check(re.fullmatch("[0-9a-f]{64}", item["revision"]), "manifest name")
        path = assets / "manifests" / item["revision"]
        manifest = json.loads(path.read_bytes())
        check(sha(path) == item["revision"] and manifest["sources"] == item["sources"]
              and manifest["source_identity"] == PORTABLE and manifest["release"] is True
              and manifest["platform"] == "windows-x64" and manifest["format"] == "b3d.assets/1",
              "portable manifest")
        worlds, contents = m20.world_data(assets, [world])
        raw = contents["worlds/" + sha256(world.encode()).hexdigest() + ".json"]
        check(worlds[world]["world_revision"] == item["revision"], "world pointer")
        scene = json.loads(raw)
        check(scene["_b3d_world"] == dict(world_id=world, world_revision=item["revision"]), "revision")
        item.update(content_sha256=worlds[world]["content_sha256"], nodes=len(scene["nodes"]),
                    meshes=len(scene["meshes"]), textures=len(scene["textures"]))
        check(item["meshes"] > 0 and item["nodes"] > 0 and (not key.startswith("blend-")
              or item["textures"] > 0), "empty scene")
        (out / key / "scene.json").write_bytes(raw)
    save(out / "inputs.json", records)


def stage(candidate, index, folder, role, path):
    row, = [p for p in index["packages"] if p["platform"] == SYSTEM and p["product"] == role]
    source = candidate / "離線 測試" / SYSTEM / role
    manifest = source / "manifest.json"
    check(sha(manifest) == row["manifest_digest"], role)
    expected, = [f["sha256"] for f in json.loads(manifest.read_bytes())["files"] if f["path"] == path]
    binary = folder / Path(path).name
    shutil.copyfile(source / path, binary)
    if not WINDOWS:
        binary.chmod(0o755)
    check(sha(binary) == expected, role + " executable")
    return binary


def verify(host, folder, row, target, env):
    request = dict(protocol="1.0", request_id=uuid4().hex, operation="game.asset.verify",
                   workspace="portable", branch="main", targets=[target],
                   parameters=dict(manifest_digest=row["revision"]))
    proc = subprocess.run([host, "--root", folder], input=(json.dumps(request) + "\n").encode(),
                          cwd=folder, capture_output=True, env=env, timeout=60)
    reply = json.loads(proc.stdout)
    check(reply["request_id"] == request["request_id"], "request identity")
    if target != row["world"]:
        check(proc.returncode and not reply["success"] and reply["error"]["code"] == "REVISION_CONFLICT",
              "wrong world accepted")
        return reply["error"]["code"]
    check(not proc.returncode and reply["success"], reply)
    item, = reply["result"]["items"]
    check(item == dict(target=target, manifest_digest=row["revision"], verified=True,
                       meshes=row["meshes"], nodes=row["nodes"]), "native manifest readback")
    return item


def play(player, folder, scene, row, env, tool, log):
    shutil.copyfile(scene, folder / "scene.json")
    check(sha(folder / "scene.json") == row["content_sha256"], "player input")
    if WINDOWS:
        script = folder / "audit.cmd"
        script.write_text(COMMANDS, encoding="ascii")
        cmd = [tool, "-sins", "-hd", "-y", ".", "-G", "-cf", script, "-logou", log]
    else:
        env = dict(env, LD_LIBRARY_PATH=str(TOOLS / "usr/lib/x86_64-linux-gnu"))
        cmd = [tool, "-f", "-yy", "-s", "4096", "-e", "trace=%file,mmap,connect",
               "-E", "LD_LIBRARY_PATH", "-o", log]
    proc = subprocess.run([*cmd, player, "--headless", "--content", "scene.json", "--ticks", "36000",
                           "--save", "state.json"], cwd=folder, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=120)
    check(not proc.returncode, proc.stdout[-600:])
    result, = [json.loads(line) for line in proc.stdout.splitlines() if line.startswith(b"{")]
    check(result["tick"] == 5207 and result["policy"]["status"] == "completed"
          and result["observation"]["returned"] and result["observation"]["rewards"] == 1
          and result["saved"] and result["content_source"] == "external"
          and result["content_sha256"] == row["content_sha256"], "headless run")
    sections = json.loads((folder / "state.json").read_bytes())["sections"]
    check(sections["overrides"]["content"] == json.loads(scene.read_bytes()), "saved content changed")
    if row["world"] == "gate":
        check(dist(sections["overrides"]["door_bindings"]["tower_door"]["center_m"], [605, 32, 1.8]) < 1e-12,
              "tower door")
    if row["world"] == "lamp":
        check(len(result["authored_lights"]) == 1, "lamp binding")
    events = parse_events(log)
    names = [Path(p).name.lower() for p in events["files"] + events["modules"]]
    check(events["modules"] and not events["errors"] and "scene.json" in names and "state.json.lock" in names,
          "incomplete file trace")
    check(not any(re.match(r"^(?:blender(?:\.exe)?|(?:lib)?python[\d.]*\.(?:dll|so.*)|bpy.*)$", n)
                  or n.endswith((".blend", ".gltf", ".png", ".py", ".pyc")) for n in names), "author runtime")
    return dict(tick=result["tick"], digest=result["digest"], content_sha256=result["content_sha256"],
                authored_lights=result["authored_lights"], log_sha256=events["log_sha256"],
                files=len(events["files"]), modules=len(events["modules"]))


@contextmanager
def sandbox():
    tmp = Path(mkdtemp(prefix="m8-run-")).resolve()
    try:
        yield str(tmp)
    finally:
        # Windows 可能短暫保留剛結束的宿主執行檔。
        for attempt in range(20):
            try:
                shutil.rmtree(tmp)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                sleep(.5)


def native(out):
    index = BASE / "packages/index.json"
    check(sha(index) == PIN, "Causeway index")
    data = json.loads(index.read_bytes())
    tool = TOOLS / ("amd64/cdb.exe" if WINDOWS else "usr/bin/strace")
    runs = {}
    with sandbox() as tmp:
        base = Path(tmp)
        host = stage(BASE, data, base, "editor", ".runtime/game/build/b3d-game.exe")
        player = stage(BASE, data, base, "player", "b3d-player.exe" if WINDOWS else "b3d-player")
        env = (dict(SystemRoot=os.environ["SystemRoot"], PATH=os.environ["SystemRoot"] + r"\System32",
                    TEMP=tmp, TMP=tmp) if WINDOWS else dict(PATH="/usr/bin:/bin", HOME=tmp, LANG="C.UTF-8"))
        for key, row in json.loads((out / "inputs.json").read_bytes()).items():
            check(key in {"gate", "lamp", "blend-old", "blend-updated"}, key)
            folder = base / key
            shutil.copytree(out / key / "assets", folder / "assets")
            verified = verify(host, folder, row, row["world"], env)
            conflict = verify(host, folder, row, "other-world", env)
            run = play(player, folder, out / key / "scene.json", row, env, tool, out / (SYSTEM+"-"+key+".log"))
            runs[key] = dict(verified=verified, wrong_world=conflict, player=run)
        save(out / (SYSTEM + ".json"), dict(host_sha256=sha(host), player_sha256=sha(player),
                                            tool_sha256=sha(tool), runs=runs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--blend", type=Path)
    parser.add_argument("--blend-report-sha256")
    parser.add_argument("--distro", default="Ubuntu")
    parser.add_argument("--linux-worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    out = args.output.resolve()
    check(not out.is_relative_to(BASE.resolve()) and out.is_relative_to(ROOT / ".runtime/m8"), "new M8 output")
    if args.linux_worker:
        check(not WINDOWS, "WSL only")
        native(out)
        return
    check(WINDOWS and bool(args.blend) == bool(args.blend_report_sha256), "Windows / paired Blender input")
    out.mkdir(parents=True)
    prepare(out, args.blend, args.blend_report_sha256)
    native(out)
    subprocess.run(["wsl", "-d", args.distro, "--exec", "python3", "-B", "scripts/" + Path(__file__).name,
                    "--linux-worker", "--output", out.relative_to(ROOT).as_posix()], cwd=ROOT,
                   check=True, timeout=600)
    inputs = json.loads((out / "inputs.json").read_bytes())
    hosts = {s: json.loads((out / (s + ".json")).read_bytes()) for s in ("windows-x64", "linux-x64")}
    for key in inputs:
        a, b = [h["runs"][key]["player"] for h in hosts.values()]
        check(a["digest"] == b["digest"] and a["authored_lights"] == b["authored_lights"], key)
    check(len({r["player"]["digest"] for r in hosts["windows-x64"]["runs"].values()}) == len(inputs),
          "distinct inputs")
    save(out / "report.json", dict(passed=True, scope="local Windows + WSL2, headless only",
                                   index_sha256=PIN, blend_report_sha256=args.blend_report_sha256,
                                   inputs=inputs, hosts=hosts))
    print(out / "report.json", sha(out / "report.json"))


if __name__ == "__main__":
    main()
