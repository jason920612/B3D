"""Offline A03/A04 field collector. Run one product per fresh destination."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

if __package__:
    from . import m20_editor_lamp as lamp
else:
    import m20_editor_lamp as lamp

HERE = Path(__file__).resolve().parent
check, digest = lamp.require, lamp.digest
KIT = ["m20_host_tools.py", "m20_sdk.py", "m20_editor_lamp.py", "m19_authoring.py",
       "m18_lamp.py", "m18_desktop_cases.py", "m20_machine.ps1", "m20_machine.sh", "m20_host_json.awk"]
NATIVE = ["m20_host.ps1", "m20_host.sh", "m20_field.ps1", "m20_field.sh"]
SUPPLEMENTAL = ["m20_field_editor_extra.py", "m20_editor_stream.py", "m20_pair_capture.py"]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def hashfile(path):
    return digest(path.read_bytes())


@contextmanager
def _temporary_package():
    """Allow Windows to release a just-stopped product image. Never suppress cleanup failure."""
    folder = TemporaryDirectory(prefix="field-")
    try:
        yield folder.name
    finally:
        for retry in range(7):
            try:
                folder.cleanup()
                break
            except PermissionError:
                if not lamp.WINDOWS or retry == 6:
                    raise
                time.sleep(.1 * 2**retry)


def product(index, release, mode, platform):
    check(release["external_distribution"] is False and platform in lamp.ROUTES and
          mode in ("editor", "sdk"), "product")
    row, = [r for r in release["packages"] if (r["platform"], r["product"]) == (platform, mode)]
    if mode == "editor":
        files, modes, _ = lamp.kit.read_editor(index, release, platform)
    else:
        suffix = ".zip" if platform == "windows-x64" else ".tar.gz"
        check(row["filename"] == f"b3d-sdk-{platform}{suffix}", "sdk filename")
        files = lamp.kit.archive(lamp.kit.pinned(index.parent/row["filename"], row["artifact_id"]),
                                 suffix == ".tar.gz")
        check(digest(files["manifest.json"]) == row["manifest_digest"], "manifest")
        manifest = json.loads(files["manifest.json"])
        check(all(row[k] == manifest[k] for k in ("product", "platform", "build_id")) and
              manifest["plan_id"] == release["plan_id"], "sdk version")
        modes = {"manifest.json": 0o644}
        for item in manifest["files"]:
            name = item["path"]
            check(name not in modes and digest(files[name]) == item["sha256"] and
                  item["mode"] in (0o644, 0o755), "sdk member")
            modes[name] = item["mode"]
        check(files.keys() == modes.keys(), "sdk inventory")
    return row, files, modes


def component(path, challenge):
    return challenge in re.split(r"[/\\]", path)


def sdk_evidence(folder, files, challenge, win):
    exe = "b3d-sdk.exe" if win else "b3d-sdk"
    ext = ".dll" if win else ".so"
    info = lamp.load(folder/"report.json")
    check(info["passed"] is True and info["case"] == "M20-A03" and
          info["sdk_sha256"] == digest(files[exe]), "sdk identity")
    records = info["commands"]
    check([r["exit"] for r in records] == [0]*6+[1,1,0], "sdk exits")
    data = []
    for i, verb in enumerate("capabilities schema doctor build inspect run run inspect run".split()):
        name = f"{i:02d}-{verb}"
        cmd = records[i]
        check(cmd["log"] == name and cmd["argv"][1] == verb and (folder/(name+".log")).is_file(),
              "sdk command")
        data.append(lamp.load(folder/(name+".json")))
    caps, schema, doctor, build, inspect, run, rejected, mismatch, retry = data
    check(caps["role"] == "sdk" and caps["abi"] == 1 and "run" in schema["commands"] and
          doctor["ok"] is True and build["ok"] is True and
          all(component(build[k], challenge) for k in ("output", "source")), "sdk challenge")
    good, bad = ("counter"+ext, "incompatible"+ext)
    hashes = {key:hashfile(folder/key) for key in (good, bad)}
    check(hashes == info["modules"], "sdk modules")
    build_log = (folder/"03-build.log").read_bytes()
    check(all(h.encode() in build_log for h in hashes.values()) and b"sdk_consumer" in build_log
          and b"100% tests passed" in build_log and challenge.encode() in build_log, "sdk consumer")
    check(all(row["ok"] is True and row["before"] == 42 and row["after"] == 44
              for row in (run, retry)) and inspect["ok"] is True, "sdk state")
    previous = rejected["error"]["details"]
    for actual in (inspect, run, previous, retry):
        active = actual["active"]
        check(active["actual_major"] == 1 and active["sha256"] == hashes[good] and
              component(active["file"], challenge), "sdk active")
    candidate = previous["candidate_error"]
    check(rejected["ok"] is False and candidate["stage"] == "abi" and
          candidate["details"]["actual_major"] == 2 and candidate["details"]["status"] == 2 and
          candidate["details"]["sha256"] == hashes[bad] and mismatch["ok"] is False and
          mismatch["error"]["stage"] == "sha256" and previous["before"] == 42 and
          previous["after"] == previous["saved"] == run["saved"] == retry["saved"] == 44, "sdk restore")


def graphics(ev, platform, row, files, challenge, execute=None):
    entry = "lamp-win" if platform == "windows-x64" else "lamp-linux"
    gui, binary, inputs = lamp.lamp_inputs(ev/entry, platform, row, files)
    for label, version in zip(("before","after"),gui["versions"]):
        check(hashfile(ev/entry/(label+".bmp")) == version["capture_sha256"], "gui capture")
    routes = {}
    for backend in lamp.ROUTES[platform]:
        folder = ev/"gpu"/backend
        device = None
        regions = {}
        for label, (raw, lights) in inputs.items():
            if execute:
                package, work = execute
                folder.mkdir(parents=True,exist_ok=True)
                source = work/f"{backend}-{label}.json"
                source.write_bytes(raw)
                frame = source.with_suffix(".bmp")
                cmd = [package/binary,"--backend",backend,"--content",source,"--frames","1","--capture",frame]
                proc = subprocess.run(cmd, cwd=work, capture_output=True, timeout=120,check=True)
                (folder/(label+".json")).write_bytes(proc.stdout)
                shutil.copyfile(frame,folder/(label+".bmp"))
            result = lamp.load(folder/(label+".json"))
            bmp = (folder/(label+".bmp")).read_bytes()
            renderer = result["renderer"]
            info = lamp.device_info(renderer,backend)
            check(device is None or device == info, "device changed")
            device = info
            shot = renderer["capture"]
            # Frame one can include multiple simulation ticks on a busy machine.
            check(component(shot["path"],challenge) and shot["sha256"] == digest(bmp)
                  and shot["width"] == 960 and shot["height"] == 540
                  and shot["tick"] == result["tick"] > 0 and result["content_sha256"] == digest(raw)
                  and result["authored_lights"] == lights, "capture")
            regions[label] = lamp.pixels(bmp,label.removesuffix("-off"))
        for label, channel in zip(("before","after"),(2,0)):
            on, off = regions[label], regions[label+"-off"]
            delta = [sum(a[c]-b[c] for a,b in zip(on,off))/len(on) for c in range(3)]
            check(delta[channel] > 2 and delta[channel] > delta[2-channel], "light response")
        routes[backend] = {k:device[k] for k in ("hardware","device","api")}
    return routes


def verify(evidence_dir: Path, index: Path, challenge: str, mode: str, platform: str):
    """Recompute from raw evidence and the pinned product. Never launch returned binaries."""
    try:
        ev = Path(evidence_dir)
        check(re.fullmatch("[0-9a-f]{64}", challenge), "challenge")
        release = lamp.load(index)
        row, files, _ = product(index, release, mode, platform)
        check((ev/"manifest.json").read_bytes() == files["manifest.json"] and
              (ev/"index.json").read_bytes() == index.read_bytes(), "input identity")
        win = platform == "windows-x64"
        routes = {}
        if mode == "sdk":
            sdk_evidence(ev/"sdk", files, challenge, win)
            freshness = "sdk/03-build.json"
        else:
            freshness = "gpu/vulkan/before.json"
            routes = graphics(ev,platform,row,files,challenge)
        result = {k:row[k] for k in ("artifact_id","build_id","manifest_digest")}
        return dict(result, passed=True, routes=routes, freshness=freshness)
    except (KeyError, IndexError, AttributeError, TypeError, OSError) as exc:
        raise ValueError("field evidence invalid") from exc


def run(args):
    mode, challenge = args.mode, args.challenge
    check(not args.editor_extra or mode == "editor", "editor extra requires editor mode")
    if args.editor_extra:
        if __package__:
            from . import m20_field_editor_extra as extra
        else:
            import m20_field_editor_extra as extra
    check(re.fullmatch("[0-9a-f]{64}", challenge) and re.fullmatch("[a-z][a-z0-9-]{0,31}", args.alias),
          "challenge or alias")
    index = args.index.resolve()
    body = lamp.kit.pinned(index, args.pin)
    release = json.loads(body)
    platform = lamp.SYSTEM
    win = lamp.WINDOWS
    row, files, modes = product(index, release, mode, platform)
    dest = args.destination.resolve()
    dest.mkdir(parents=True, exist_ok=False)
    ev = dest/"host"/"evidence"
    ev.mkdir(parents=True)
    (ev/"manifest.json").write_bytes(files["manifest.json"])
    (ev/"index.json").write_bytes(body)
    def machine(stage):
        target = dest/(stage+".json")
        cmd = (["powershell.exe","-NoProfile","-File", HERE/"m20_machine.ps1","-OutputFile",target,
                "-Index",index,"-TrustedIndexSha256",args.pin] if win else
               ["bash", HERE/"m20_machine.sh", target,index,args.pin])
        env = os.environ.copy()
        if args.shared_host:
            cmd.append("-SharedHost" if win else "--shared-host")
        if win:
            env.pop("PSMODULEPATH", None)
            if args.ninja_sha256:
                cmd.extend(["-TrustedNinjaSha256",args.ninja_sha256])
        subprocess.run(cmd, check=True, timeout=180, env=env)
        return hashfile(target)
    started = now()
    before = machine("before")
    try:
        with _temporary_package() as tmp:
            root = Path(tmp).resolve()
            package = root/mode
            for name, data in files.items():
                path = package/name
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as stream:
                    stream.write(data)
                if not win:
                    path.chmod(modes[name])
            work = root/challenge
            work.mkdir()
            env = dict(os.environ, PYTHONOPTIMIZE="0", PYTHONDONTWRITEBYTECODE="1")
            if mode == "sdk":
                output = work/"sdk"
                subprocess.run([sys.executable,"-B",HERE/"m20_sdk.py",package,output],check=True,
                               env=env,cwd=root,timeout=2100)
                (ev/"sdk").mkdir()
                for p in output.iterdir():
                    if p.is_file() and p.suffix in (".log",".json"):
                        shutil.copyfile(p, ev/"sdk"/p.name)
                for name in lamp.load(output/"report.json")["modules"]:
                    check(name in ("counter.dll","incompatible.dll","counter.so","incompatible.so"), "module")
                    shutil.copyfile(output/"獨立 build"/name, ev/"sdk"/name)
            else:
                target = ev/("lamp-win" if win else "lamp-linux")
                subprocess.run([sys.executable,"-B",HERE/"m18_lamp.py",package,"--output",target],
                               check=True, env=env,cwd=root,timeout=600)
                graphics(ev,platform,row,files,challenge,(package,work))
                if args.editor_extra:
                    extra.launch(package, work, ev, env)
            check({p.relative_to(package).as_posix():hashfile(p) for p in package.rglob("*") if p.is_file()}
                  == {k:digest(v) for k,v in files.items()}, "product changed")
    finally:
        after = machine("after")
    result = verify(ev, index, challenge, mode, platform)
    if args.editor_extra:
        request = dict(mode=mode, challenge=challenge, platform=platform, release_id=release["release_id"],
                       index_sha256=digest(body), artifact_id=row["artifact_id"])
        observed = extra.verify(ev, index, request, lamp.load(dest/"before.json"))
        result["editor_extra_sha256"] = observed["evidence_sha256"]
    sums = ev/"SHA256SUMS"
    sums.write_bytes("".join(f"{hashfile(p)}  {p.relative_to(ev).as_posix()}\n"
                             for p in sorted(ev.rglob("*")) if p.is_file()).encode())
    lamp.save(dest/"run.json",dict(schema="b3d.field.1",platform=platform,challenge=challenge,alias=args.alias,
              release_id=release["release_id"],index_sha256=digest(body),mode=mode,graphics=mode=="editor",
              started_at=started,finished_at=now(),before_sha256=before,after_sha256=after,
              host_checksums_sha256=hashfile(sums)))
    print(json.dumps(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    kit = sub.add_parser("pack")
    kit.add_argument("zip",type=Path)
    kit.add_argument("--all-products",action="store_true",
                     help="Include the standalone player and server scripts and an offline guide")
    kit.add_argument("--supplemental", action="store_true",
                     help="With --all-products, add editor viewport, live streams and paired collection")
    job = sub.add_parser("run")
    job.add_argument("index", type=Path)
    job.add_argument("pin")
    job.add_argument("destination", type=Path)
    job.add_argument("mode",choices=("sdk","editor"))
    job.add_argument("challenge")
    job.add_argument("alias")
    job.add_argument("--ninja-sha256",help="Pin the known Windows Ninja executable for inventory")
    job.add_argument("--shared-host",action="store_true",
                     help="Mark both inventories as using shared hardware")
    job.add_argument("--editor-extra", action="store_true",
                     help="Collect the interactive editor viewport and embedded server streams")
    args = parser.parse_args()
    if args.action == "run":
        run(args)
    else:
        if args.supplemental and not args.all_products:
            parser.error("--supplemental requires --all-products")
        members = KIT + (NATIVE if args.all_products else []) + (SUPPLEMENTAL if args.supplemental else [])
        sources = {"scripts/" + name: (HERE/name).read_bytes() for name in members}
        docs = HERE.parent/"docs/game"
        sources["M20_HOST_TOOLS.md"] = (docs/"M20_HOST_TOOLS.md").read_bytes()
        if args.all_products:
            sources["README.md"] = (docs/"M20_FIELD_GUIDE.md").read_bytes()
        if args.supplemental:
            for name in ("M20_FIELD_EDITOR.md", "M20_FIELD_NETWORK.md"):
                sources[name] = (docs/name).read_bytes()
        with ZipFile(args.zip,"x",compression=ZIP_DEFLATED) as bundle:
            for name, raw in sources.items():
                if name.endswith((".awk",".sh")):
                    raw = raw.replace(b"\r\n",b"\n")
                bundle.writestr(ZipInfo(name), raw, compress_type=ZIP_DEFLATED)
        print(hashfile(args.zip))


if __name__ == "__main__":
    main()
