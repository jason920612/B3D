"""M20-A04。從核對過的 editor 包重播 Tk 路燈、切換光強並驗證畫面。"""
import argparse
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile
from tarfile import TarError

if __package__:
    from . import m19_authoring as kit
else:
    import m19_authoring as kit

WINDOWS = os.name == "nt"
SYSTEM = "windows-x64" if WINDOWS else "linux-x64"
ROUTES = {"windows-x64": ("d3d12", "vulkan"), "linux-x64": ("vulkan",)}
ROOT = ".runtime/game/build/"
WORLD = "street_lamp"
LABELS = ("before", "after")
require = kit.require
digest = kit.digest


def load(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open("xb") as f:
        f.write((json.dumps(data, sort_keys=True, indent=2) + "\n").encode())


def lamp_inputs(folder, platform, row, files):
    """重查兩個 GUI 版本及另啟 CLI 的實例讀回，不接受只有截圖的報告。"""
    report = load(folder/"report.json")
    player = ROOT + ("b3d-island.exe" if platform == "windows-x64" else "b3d-island")
    require(report["manifest_sha256"] == row["manifest_digest"] and report["platform"] == platform
            and report["build_id"] == row["build_id"] and report["legacy"] is False
            and report["source"] == digest(files["game/editor/street_lamp.gltf"])
            and report["host"] == digest(files[ROOT+"b3d-game.exe"])
            and report["player"] == digest(files[player]), "editor_identity")
    require(all(report[k] is True for k in ("passed", "bundled", "source_unchanged", "photometry_verified"))
            and report["missing_blender"] == "MISSING_DEPENDENCY", "lamp_status")
    def rows(name):
        return [json.loads(line) for line in (folder/name).read_bytes().splitlines()]
    gui, cli = rows("gui.jsonl"), rows("cli.jsonl")
    require([g["operation"] for g in gui] == [
        "game.asset.compile", "game.play.start", "game.editor.plan",
        "game.editor.apply", "game.asset.compile", "game.play.start"] and
        all(g["interaction"]["mapped"] and g["response"]["success"] for g in gui), "tk_actions")
    versions = report["versions"]
    require(len(versions) == 2 and all(versions[0][k] != versions[1][k]
            for k in ("revision", "manifest", "instance")), "two_edits")
    require(gui[2]["response"]["result"]["plan_id"] == gui[3]["request"]["parameters"]["plan_id"]
            and gui[3]["response"]["result"]["revision"] == versions[1]["revision"]
            and gui[3]["request"]["base_revision"] == versions[0]["revision"], "edit_commit")
    displayed = rows("inspector.jsonl")
    require(displayed == [dict(revision=v["revision"], field=field, value=v[field])
                          for v in versions for field in ("light", "base_color", "position")], "inspector")
    latest, = [c["reply"]["result"]["items"][0] for c in cli
               if c["args"][:4] == ["game","editor","scene",WORLD]]
    require(latest["revision"] == latest["asset_revision"] == versions[1]["revision"]
            and latest["nodes"][WORLD]["light"] == versions[1]["light"], "cli_scene")
    data = {}
    for i, v in enumerate(versions):
        compiled, started = gui[4*i:4*i+2]
        require(compiled["request"]["parameters"]["sources"] == [{"asset_id":WORLD,"revision":v["revision"]}]
                and compiled["response"]["result"]["items"][0]["manifest_digest"] ==
                started["request"]["parameters"]["manifest_digest"] == v["manifest"]
                and started["response"]["result"]["items"][0]["instance_id"] == v["instance"], "tk_compile")
        entities, = [c["reply"]["result"]["items"][0] for c in cli
                     if c["args"][:4] == ["game","play","entities",v["instance"]]]
        require(entities["manifest_digest"] == v["manifest"] and entities["tick"] == 1
                and entities["entities"][WORLD] == v["observed"], "cli_instance")
        label = LABELS[i]
        raw = (folder/(label+".json")).read_bytes()
        scene = json.loads(raw)
        node = scene["nodes"][WORLD]
        color = ([1,.5,.1], [.1,.6,1])[i]
        pos = [-10, (29,35)[i], 2.6]
        cd = (120,320)[i]
        light = v["observed"]["lighting"]
        require(light == dict(position=pos, intensity=cd, unit="cd", color=color, id=WORLD, kind="point",
                              ground_lux=light["ground_lux"])
                and math.isclose(light["ground_lux"], cd / pos[2]**2, rel_tol=1e-7)
                and node["light"] == v["light"] == v["observed"]["light"] ==
                dict(type="POINT", kind="point", color=color, intensity=cd, unit="cd")
                and [node["matrix"][k] for k in (3,7,11)] == v["position"] == pos, "lamp_content")
        original = load(folder/(label+".player.json"))
        require(original["content_sha256"] == digest(raw) and original["authored_lights"] == [light],
                "original_content")
        node["light"]["intensity"] = 0
        data[label] = raw, [light]
        data[label+"-off"] = json.dumps(scene, sort_keys=True).encode(), []
    return report, player, data


def device_info(renderer, backend):
    dev = renderer["device"]
    require(renderer["requested"] == renderer["backend"] == renderer["capture"]["backend"]
            == dev["backend"] == backend and dev["available"] is True and renderer["fallbacks"] == []
            and renderer["frames"] == renderer["capture"]["frame"] == 1, "backend_or_fallback")
    api, name = dev["api"], dev["name"]
    driver = dev.get("driver_info") or dev.get("driver")
    require(isinstance(name, str) and name.strip() and isinstance(driver,str) and driver.strip(), "device_info")
    if backend == "vulkan":
        require(re.fullmatch(r"\d+\.\d+(?:\.\d+)?", api) and tuple(map(int,api.split("."))) >= (1,3),
                "unsupported_vulkan")
        hardware = type(dev["device_type"]) is int and dev["device_type"] in (1,2)
    else:
        require(api == "D3D12", "unsupported_d3d12")
        hardware = dev["software"] is False
    if (dev.get("software") is True or dev.get("device_type") == 4
            or re.search("llvmpipe|lavapipe|swiftshader|warp|basic render|unknown|software",name,re.I)):
        hardware = False
    return dict(backend=backend, api=api, device=name, driver=driver, hardware=hardware)


def pixels(bmp, label):
    require(bmp[:2] == b"BM" and len(bmp) == 54+960*540*4 and struct.unpack_from("<I",bmp,10)[0] == 54
            and struct.unpack_from("<iiHHI",bmp,18) == (960,-540,1,32,0), "bmp_layout")
    left = 680 if label == "before" else 200
    return [bmp[54+(y*960+x)*4:57+(y*960+x)*4] for y in range(455,485) for x in range(left,left+80)]


def replay_proof(folder, label, raw, result):
    """驗證重播使用產品自己寫出的完整首步，不修改初始世界、輸入或預期摘要。"""
    source = (folder/(label+".trace.jsonl")).read_bytes()
    first = (folder/(label+".first.jsonl")).read_bytes()
    recording = (folder/(label+".record.json")).read_bytes()
    recorded = json.loads(recording)
    lines = source.splitlines(keepends=True)
    require(len(lines) >= 2 and first == b"".join(lines[:2]), "first_tick_prefix")
    header = json.loads(lines[0])
    initial = header["initial"]
    steps = [json.loads(line) for line in lines[1:]]
    require(header["format"] == "island.trace.1" and initial["mode"] == "windowed"
            and initial["tick"] == 0 and initial["content"] == json.loads(raw)
            and initial["manifest_digest"] == recorded["content_sha256"] == digest(raw),
            "first_tick_source")
    require(recorded["replayed"] is False and recorded["digest"] == steps[-1]["digest"]
            and recorded["tick"] == len(steps) and all(step["tick"] == i
            for i, step in enumerate(steps, 1)), "recording_incomplete")
    require(result["replayed"] is True and result["tick"] == 1
            and result["digest"] == steps[0]["digest"], "first_tick_diverged")
    return dict(trace_sha256=digest(source), replay_sha256=digest(first),
                recording_sha256=digest(recording), recorded_ticks=len(steps))


def measure(folder, backend, data):
    info, shots = None, {}
    for label, (raw, lights) in data.items():
        result = load(folder/(label+".json"))
        bmp = (folder/(label+".bmp")).read_bytes()
        renderer = result["renderer"]
        device = device_info(renderer,backend)
        require(info is None or device == info, "adapter_changed")
        info = device
        capture = renderer["capture"]
        require(capture["sha256"] == digest(bmp) and capture["width"] == 960 and capture["height"] == 540
                and capture["tick"] == result["tick"] == 1
                and result["content_sha256"] == digest(raw) and result["authored_lights"] == lights,
                "capture_content")
        shots[label] = dict(content_sha256=digest(raw), capture_sha256=digest(bmp),
                            report_sha256=digest((folder/(label+".json")).read_bytes()))
        if result["replayed"]:
            shots[label]["first_tick"] = replay_proof(folder, label, raw, result)
    delta = {}
    for label, channel in zip(LABELS, (2,0)):
        on, off = (pixels((folder/(s+".bmp")).read_bytes(),label) for s in (label,label+"-off"))
        means = [sum(x[c]-y[c] for x,y in zip(on,off))/len(on) for c in range(3)]
        require(means[channel] > 2 and means[channel] > means[2-channel], "light_response_"+label)
        delta[label] = means[::-1]
    return dict(info, passed=True, frames=len(shots), mean_rgb_delta=delta, shots=shots)


def render(editor, modes, path, folder, data, backends, first_tick_replay=False):
    with TemporaryDirectory(prefix="b3d-lamp-") as temp:
        base = Path(temp).resolve()
        package = base/"editor"
        for name, content in editor.items():
            dest = package/name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as f:
                f.write(content)
            if not WINDOWS:
                dest.chmod(modes[name])
        binary = package/path
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        if WINDOWS:
            env["PATH"] = os.pathsep.join((str(binary.parent),str(Path(os.environ["SystemRoot"])/"System32")))
        for backend in backends:
            out = folder/backend
            out.mkdir(parents=True)
            for label,(content,_) in data.items():
                src = base/(backend+"-"+label+".json")
                src.write_bytes(content)
                capture = src.with_suffix(".bmp")
                command = [binary, "--backend", backend, "--content", src]
                if first_tick_replay:
                    trace = out/(label+".trace.jsonl")
                    first = out/(label+".first.jsonl")
                    record = subprocess.run(command+["--frames","1","--trace",trace], cwd=base,
                                            env=env, capture_output=True, timeout=90, check=True)
                    (out/(label+".record.json")).write_bytes(record.stdout)
                    first.write_bytes(b"".join(trace.read_bytes().splitlines(keepends=True)[:2]))
                    command.extend(["--replay",first,"--capture-tick","1"])
                else:
                    command.extend(["--frames","1"])
                command.extend(["--capture", capture])
                proc = subprocess.run(command, cwd=base, env=env, capture_output=True, timeout=90)
                if proc.returncode:
                    raise RuntimeError((backend,label,proc.returncode,proc.stderr[-512:],proc.stdout[-512:]))
                (out/(label+".json")).write_bytes(proc.stdout)
                (out/(label+".bmp")).write_bytes(capture.read_bytes())
            measure(out, backend, data)
        require({p.relative_to(package).as_posix():digest(p.read_bytes()) for p in package.rglob("*") if p.is_file()}
                == {n:digest(v) for n,v in editor.items()}, "extracted_files_changed")


def inspect_platform(evidence_dir, index, release, platform, execute=False, first_tick_replay=False):
    source = evidence_dir.parent / ("lamp-win" if platform=="windows-x64" else "lamp-linux")
    folder = evidence_dir / platform
    files, modes, artifact = kit.read_editor(index, release, platform)
    row, = [p for p in release["packages"] if p["product"]=="editor" and p["platform"]==platform]
    report, player, data = lamp_inputs(source,platform,row,files)
    if execute:
        require(platform == SYSTEM and not folder.exists(), "platform_or_destination")
        render(files,modes,player,folder,data,ROUTES[platform],first_tick_replay)
    versions = [dict(revision=v["revision"], manifest=v["manifest"], instance=v["instance"],
                     ground_lux=v["observed"]["lighting"]["ground_lux"]) for v in report["versions"]]
    inputs = {n:digest((source/n).read_bytes()) for n in (
        "gui.jsonl","cli.jsonl","inspector.jsonl","report.json","before.json","after.json",
        "before.player.json","after.player.json")}
    routes = {b:measure(folder/b,b,data) for b in ROUTES[platform]}
    return dict(artifact_id=artifact,build_id=row["build_id"],manifest_digest=row["manifest_digest"],
                player_sha256=report["player"], versions=versions, inputs=inputs, routes=routes)


def summarize(evidence_dir, index, pin):
    raw = kit.pinned(index,pin)
    release = json.loads(raw)
    require(release["external_distribution"] is False, "local_only")
    editors = {p:inspect_platform(evidence_dir,index,release,p) for p in ROUTES}
    return dict(release_id=release["release_id"],index_sha256=digest(raw), editors=editors,
                scope="local_editor_playback_only", clean_host_verified=False, external_distribution=False)


def verify(evidence_dir, index, trusted_report_sha256):
    """只讀回原始證據及兩個 editor，逐幀重算，不啟動產品。"""
    evidence_dir, index = Path(evidence_dir), Path(index)
    try:
        report = json.loads(kit.pinned(evidence_dir/"report.json",trusted_report_sha256))
        computed = summarize(evidence_dir,index,report["index_sha256"])
        require(computed==report, "editor_lamp_report_mismatch")
        return computed
    except (KeyError, IndexError, TypeError, AttributeError, OSError, BadZipFile, TarError, struct.error) as exc:
        raise ValueError("editor_lamp_evidence_invalid") from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "report", "verify"))
    parser.add_argument("base",type=Path, help="Directory with packages, lamp-win and lamp-linux")
    parser.add_argument("--output",default="lamp-gpu")
    parser.add_argument("--first-tick-replay", action="store_true",
                        help="Record a windowed trace and capture the replay of its first tick")
    parser.add_argument("--sha256",required=True,help="Index digest for capture/report or report digest for verify")
    args = parser.parse_args()
    require(not args.first_tick_replay or args.action=="capture", "capture_only")
    require(re.fullmatch(r"[a-z][a-z0-9-]*",args.output), "output_name")
    base = args.base.resolve()
    index, target = base/"packages/index.json", base/args.output
    if args.action=="capture":
        release = json.loads(kit.pinned(index,args.sha256))
        require(release["external_distribution"] is False, "local_only")
        editor = inspect_platform(target,index,release,SYSTEM,execute=True,
                                  first_tick_replay=args.first_tick_replay)
        print(json.dumps({b:r["mean_rgb_delta"] for b,r in editor["routes"].items()}))
        return
    if args.action=="report":
        report = summarize(target,index,args.sha256)
        save(target/"report.json",report)
        pin = digest((target/"report.json").read_bytes())
    else:
        pin = args.sha256
    checked = verify(target,index,pin)
    print(json.dumps(dict(report_sha256=pin,release_id=checked["release_id"],
                          hardware={p:{b:r["hardware"] for b,r in e["routes"].items()}
                                    for p,e in checked["editors"].items()})))


if __name__ == "__main__":
    main()
