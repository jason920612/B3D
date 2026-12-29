"""核對研究來源集合。只有明確信任十模組來源摘要後才在新目錄編譯 Linux 宿主。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m19linux, m19source
from b3d.m19state import digest, file_digest
from scripts import m19_authoring


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def source_set():
    modules = list(m19source.MODULE_FILES)
    source = m19source.source_tree(modules)
    required = source.copy()
    for group in (["core"], ["memory"], ["trial"], m19source.DEFAULT):
        required.update(m19source.source_tree(group))
    paths = [path for path in (ROOT / "game").rglob("*") if path.is_file()]
    paths += [ROOT / name for name in (*m19_authoring.EXTRA, m19_authoring.MODULE_CLI)]
    snapshot = {path.relative_to(ROOT).as_posix(): file_digest(path) for path in paths}
    kit = m19_authoring.sources(ROOT, snapshot)
    require(kit == required, sorted(kit.keys() ^ required.keys()))
    require(m19source.MODULE_EDIT <= source.keys(), "missing editable files")
    sha = digest({"modules": modules, "files": m19source.hashes(source)})
    return dict(modules=modules, sources=len(kit), host_inputs=len(source), source_digest=sha,
                kit_digest=digest(m19source.hashes(kit))), {key: kit[key] for key in source}


def probe(exe, work):
    def call(name, target, *, workspace=None, **parameters):
        packet = dict(protocol="1.0", operation=name, targets=[target],
                      request_id=name, parameters=parameters)
        proc = subprocess.run([exe, "--root", str(work / (workspace or target))], input=json.dumps(packet) + "\n",
                              capture_output=True, text=True, timeout=90)
        reply = json.loads(proc.stdout)
        require(proc.returncode == 0 and reply["success"], reply.get("error"))
        result = reply["result"]
        return result["items"][0] if "items" in result else result

    body = dict(entity_id="marker", position_m=[3, 0, 0],
                shape=dict(kind="sphere", radius_m=1), response="query")
    scene = call("game.physics.configure", "harbor", bodies=[body], gravity_mps2=[0, 0, 0])
    rotation = scene["capabilities"]["box3d"]["free_rotation"]
    require(rotation == "implicit_midpoint_cayley", "rotation capability")
    item = call("game.crowd.simulate", "coast", scenario="island.walk", ticks=4200, workers=1)
    require(item["target"] == "coast" and len(item["tile_digests"]) == 3 and not item["blocked"] and item["complete"],
            "island simulation")
    plan = call("game.world.plan", "coastal", cells=["0,0", "1,0"], workers=1)
    revision = call("game.world.build", "coastal", plan_id=plan["plan_id"])["revision"]
    instance = call("game.runtime.create", "coastal", fixture="counter", seed=42)["instance_id"]
    active = []
    for tick, cell in enumerate(("0,0", "1,0"), 1):
        frame = call("game.world.stream", instance, workspace="coastal", tick=tick,
                     sources=[dict(source_id="car", cells=[cell])])
        require(frame["committed"] and frame["tick"] == tick and cell in frame["activated"], "stream")
        active.append(cell)
    return dict(free_rotation=rotation, scenario=item["scenario"], tile_digests=item["tile_digests"],
                tick=item["tick"], detour=item["detour"], world_revision=revision, activated=active)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--output", type=Path)
    cli.add_argument("--trusted-digest")
    args = cli.parse_args()
    report, source = source_set()
    if not args.trusted_digest and args.output is None:
        print(json.dumps(report, indent=2))
        return
    require(args.trusted_digest == report["source_digest"] and args.output, "approval mismatch")
    work = args.output.resolve()
    work.mkdir(mode=0o700)
    host = work / "host"
    built = m19linux.compile_tree(host, source, report["modules"], time.monotonic() + 3600, 4 << 30)
    require(built["source_digest"] == args.trusted_digest, "source drift")
    out = host / "out"
    units = {Path(row["file"]).resolve().relative_to(host).as_posix()
             for row in json.loads((out / "compile_commands.json").read_bytes())}
    compiled = ["game/" + path for path in (
        "npc/island.cpp", "npc/landing.cpp", "world/stream.cpp", "network/simulation.cpp",
        "network/live.cpp", "play/island.cpp", "physics/query.cpp", "physics/solver.cpp",
        "render/dispatch.cpp", "render/scene.cpp", "render/assets_scene.cpp")]
    require(set(compiled) <= units, sorted(set(compiled) - units))
    headers = (out / "headers.log").read_text()
    for name in ("physics/rotation.hpp", "npc/island.hpp", "network/streams.hpp", "world/stream.hpp"):
        require(name in headers, name)
    binaries = {Path(built[key]).name: file_digest(Path(built[key]))
                for key in ("executable", "network_server", "network_client")}
    report.update(platform="linux-x86_64", jobs=int(m19source.build_jobs()),
                  toolchain_digest=built["toolchain_digest"], binaries=binaries, compiled=compiled,
                  probes=probe(built["executable"], work))
    require(source_set()[1] == source, "input changed during checks")
    data = json.dumps(report, indent=2) + "\n"
    (work / "report.json").write_bytes(data.encode())
    print(data)


if __name__ == "__main__":
    main()
