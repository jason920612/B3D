"""Independent M8 CLI and Causeway generator reproductions on two hosts."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier, BrokenBarrierError
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d.m20 import checked, digest, encode, world_data
from scripts import m20_causeway_worlds as cw

WORLDS = ("gate", "lamp")
LANES = ("a", "b")
HOSTS = ("windows", "linux")
REFERENCE = ROOT / "docs/game/M20_CAUSEWAY_M8.json"
FROZEN = "447832b0e5a681732e0e256402a41b279edc51cf10440d0006681f5d4f8b20a7"
PYTHON = [sys.executable, "-B"]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def save(path, value):
    with path.open("xb") as stream:
        stream.write((json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode())


def inputs():
    names = (*cw.INPUTS, "scripts/check_m20_parallel_worlds.py", "b3d/game_commands_m8.py",
             "b3d/m8_assets.py", "b3d/m8_compile.py", "b3d/m8_exchange.py", "b3d/m20.py")
    return {key: digest((ROOT / key).read_bytes()) for key in names}


def invoke(argv, env, packet=None):
    with subprocess.Popen(PYTHON + argv, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env) as proc:
        start = time.time_ns()
        try:
            out, err = proc.communicate(None if packet is None else encode(packet), timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        end = time.time_ns()
        if proc.returncode:
            raise RuntimeError((err or out)[-1000:].decode("utf8", "replace"))
        reply = json.loads(out)
        if packet is not None:
            require(reply["success"] is True and reply["request_id"] == packet["request_id"], "CLI response")
            reply, = reply["result"]["items"]
        return reply, dict(pid=proc.pid, start=start, end=end)


def request(ws, op, name, **params):
    return dict(protocol="1.0", request_id=uuid4().hex, workspace=str(ws), branch="main",
                operation="game.asset." + op, targets=[name], parameters=params,
                options=dict(idempotency_key=uuid4().hex))


def build(job, root, out, ready, recipe):
    tmp = root / ("暫存 " + job)
    tmp.mkdir()
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp), PYTHONUTF8="1",
               PYTHONDONTWRITEBYTECODE="1")
    lane, name = job.split("-")
    if name == "generator":
        ready.wait()
        result, timing = invoke([str(ROOT/cw.INPUTS[0]), "--source", str(ROOT),
                                 "--work-root", str(tmp)], env)
        save(out / (job+".json"), result)
    else:
        ws = tmp / "工作 區"
        invoke(["-m","b3d","workspace","init","causeway","--path",str(ws),"--json"], env)
        src = ws / (name + ".gltf")
        raw = cw.gltf(recipe, name)
        with src.open("xb") as f:
            f.write(raw)
        cli = ["-m","b3d","execute","--stdin","--json"]
        original, _ = invoke(cli, env, request(ws, "import", name, format="gltf", path=src.name, authorized=True))
        require(not original["losses"] and original["source_digest"] == digest(raw), "import changed source")
        packet = request(ws, "compile", name, sources=[dict(asset_id=name, revision=original["revision"])],
                         release=True, portable=True, package_path="輸出 包")
        ready.wait()
        result, timing = invoke(cli, env, packet)
        timing["local_revision"] = original["revision"]
        require(result["published"] is True and src.read_bytes() == raw, "unpublished or changed source")
        package = ws / "輸出 包"
        dst = out / lane / name
        dst.mkdir(parents=True)
        for p in package.rglob("*"):
            if p.is_file():
                dest = dst / p.relative_to(package)
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as f:
                    f.write(p.read_bytes())
        versions, payloads = world_data(dst/"assets", [name])
        require(result["manifest_digest"] == versions[name]["world_revision"], "CLI package identity")
        manifest = json.loads((dst/"assets/manifests"/result["manifest_digest"]).read_bytes())
        require(result["portable_sources"] == manifest["sources"], "CLI portable source")
        with (dst/"scene.json").open("xb") as f:
            f.write(payloads["worlds/" + digest(name.encode()) + ".json"])
    timing["temp_sha256"] = digest(str(tmp).encode())
    return timing


def overlap(jobs):
    return min(r["end"] for r in jobs) - max(r["start"] for r in jobs)


def run(args):
    platform = "windows" if os.name == "nt" else "linux"
    require(os.name == "nt" or sys.platform == "linux", "expected Windows or Linux")
    out = args.output.resolve()
    out.mkdir(parents=True)
    before = inputs()
    recipe = json.loads((ROOT/cw.INPUTS[1]).read_bytes())
    require(digest(recipe) == cw.RECIPE, "recipe")
    jobs = [lane + "-" + name for lane in LANES for name in (*WORLDS, "generator")]

    def synchronize():
        if args.sync is not None:
            (args.sync/platform).touch(exist_ok=False)
            deadline = time.monotonic()+90
            while not all((args.sync/h).is_file() for h in HOSTS):
                require(time.monotonic() < deadline, "other host did not arrive")
                time.sleep(.02)

    ready = Barrier(len(jobs), action=synchronize, timeout=150)
    with TemporaryDirectory(dir=args.work_root, prefix="m8-") as base:
        with ThreadPoolExecutor(len(jobs)) as pool:
            workers = {job: pool.submit(build, job, Path(base).resolve(), out, ready, recipe) for job in jobs}
            for worker in workers.values():
                worker.add_done_callback(lambda f: ready.abort() if f.exception() else None)
        # Preserve the CLI error which caused a peer to abort the barrier.
        for worker in workers.values():
            if worker.exception() and not isinstance(worker.exception(), BrokenBarrierError):
                worker.result()
        timings = {job: worker.result() for job, worker in workers.items()}
    require(inputs() == before, "build inputs changed")
    require(overlap(timings.values()) > 0, "rebuilds did not overlap")
    save(out/"run.json", dict(platform=platform, python=sys.version.split()[0], inputs=before, jobs=timings,
                              synchronized=args.sync is not None))
    print(platform, "6 concurrent processes")


def inspect(folder, name):
    versions, payloads = world_data(folder/"assets", [name])
    world = versions[name]
    mid = world["world_revision"]
    key = digest(name.encode())
    files = {p.relative_to(folder).as_posix():p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    manifest = json.loads(files["assets/manifests/" + mid])
    source, = manifest["sources"]
    require(manifest["source_identity"] == "b3d.portable/1" and source["asset_id"] == name, "source identity")
    blocks = {v for group in manifest["blocks"].values() for v in group.values()}
    expected = {"assets/blocks/"+v for v in blocks} | {"assets/worlds/"+key, "assets/manifests/"+mid, "scene.json"}
    require(set(files) == expected and files["scene.json"] == payloads["worlds/"+key+".json"], "file inventory")
    scene = json.loads(files["scene.json"])
    require(scene.pop("_b3d_world") == dict(world_id=name, world_revision=mid), "scene identity")
    return files, dict(**world, portable_source=checked(source["revision"]), scene_sha256=digest(scene),
                       platform=manifest["platform"], files=len(files), bytes=sum(map(len, files.values())),
                       file_map_sha256=digest({k:digest(v) for k,v in files.items()}))


def compare(args):
    raw = REFERENCE.read_bytes()
    require(digest(raw) == FROZEN, "frozen Causeway record changed")
    frozen = json.loads(raw)
    reference, worlds, systems, temps = {}, {}, {}, set()
    revisions = {name:set() for name in WORLDS}
    all_jobs = []
    for host in HOSTS:
        root = getattr(args, host)
        info = json.loads((root/"run.json").read_bytes())
        jobs = info["jobs"]
        require(info["platform"] == host and info["inputs"] == inputs(), "host or generator mismatch")
        require(len({r["pid"] for r in jobs.values()}) == len(jobs) == 6 and overlap(jobs.values()) > 0,
                "parallel processes")
        all_jobs.extend(jobs.values())
        temps.update(r["temp_sha256"] for r in jobs.values())
        systems[host] = dict(python=info["python"], processes=len(jobs), overlap_ns=overlap(jobs.values()),
                             synchronized=info["synchronized"])
        for lane in LANES:
            generator = json.loads((root/(lane+"-generator.json")).read_bytes())
            require(generator["portable"] is True and set(generator["worlds"]) == set(WORLDS)
                    and all(generator[k] == frozen[k] for k in ("source_sha256","gltf_sha256","scene_sha256")),
                    "Causeway semantic drift")
            for name in WORLDS:
                local = checked(jobs[lane+"-"+name]["local_revision"])
                files, world = inspect(root/lane/name, name)
                require(reference.setdefault(name,files) == files and worlds.setdefault(name,world) == world,
                        f"{host}/{lane}/{name} byte mismatch")
                require(local != world["portable_source"] == generator["portable_sources"][name]
                        and world["scene_sha256"] == generator["scene_sha256"][name]
                        and generator["worlds"][name] == {k: world[k] for k in (
                            "source", "world_revision", "content_sha256")}, "generator mismatch")
                revisions[name].add(local)
    require(len(temps) == 12 and all(len(s) == 4 for s in revisions.values()), "workspace isolation")
    if any(system["synchronized"] for system in systems.values()):
        require(all(system["synchronized"] for system in systems.values()) and overlap(all_jobs) > 0,
                "paired runs did not overlap")
    for key in ("world_revision","content_sha256","portable_source"):
        require(len({row[key] for row in worlds.values()}) == 2, "world alias")
    report = dict(schema="b3d.parallel-worlds.1", inputs=inputs(), reference_sha256=FROZEN,
                  systems=systems, cross_host_overlap_ns=max(0,overlap(all_jobs)), temp_count=len(temps),
                  local_revisions={k:len(v) for k,v in revisions.items()}, worlds=worlds,
                  cli_copies_per_world=4, generator_checks_per_world=4, byte_identical=True)
    save(args.output, report)
    print(digest(args.output.read_bytes()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    job = sub.add_parser("run")
    job.add_argument("output", type=Path)
    job.add_argument("--work-root", type=Path)
    job.add_argument("--sync", type=Path, help="Fresh shared directory for paired Windows/WSL execution")
    job.set_defaults(action=run)
    audit = sub.add_parser("compare")
    audit.add_argument("windows", type=Path)
    audit.add_argument("linux", type=Path)
    audit.add_argument("output", type=Path)
    audit.set_defaults(action=compare)
    options = parser.parse_args()
    options.action(options)
