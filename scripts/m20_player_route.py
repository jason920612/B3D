"""Run the complete route using the unpacked player and every required native backend."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(candidate, out):
    windows = os.name == "nt"
    platform = "windows-x64" if windows else "linux-x64"
    required = ["d3d12", "vulkan"] if windows else ["vulkan"]
    index = json.loads((candidate/"packages/index.json").read_bytes())
    row, = [r for r in index["packages"] if r["product"]=="player" and r["platform"]==platform]
    check(digest(candidate/"packages"/row["filename"])==row["artifact_id"], "archive digest")
    base = candidate/"離線 測試"/platform/"player"
    manifest = base/"manifest.json"
    check(digest(manifest)==row["manifest_digest"], "manifest digest")
    files = json.loads(manifest.read_bytes())["files"]
    for item in files:
        check(digest(base/item["path"])==item["sha256"], item["path"])
    binary = base/("b3d-player.exe" if windows else "b3d-player")
    options = {}
    if windows:
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        options["startupinfo"] = si
    out.mkdir(parents=True)
    report = dict(release_id=index["release_id"], platform=platform, artifact_id=row["artifact_id"],
                  executable=digest(binary), required=required, runs={}, passed=False)

    def record():
        (out/"report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf8")

    def play(name, *args):
        print(name, flush=True)
        t = time.monotonic()
        p = subprocess.run([binary,*args], cwd=base, capture_output=True, timeout=1200, **options)
        (out/(name+".json")).write_bytes(p.stdout)
        (out/(name+".stderr")).write_bytes(p.stderr)
        entry = report["runs"][name] = dict(code=p.returncode, elapsed_s=time.monotonic()-t,
                                             args=list(map(str,args)))
        record()
        check(p.returncode==0, f"{name} exit {p.returncode}")
        state = json.loads(p.stdout)
        entry.update({k:state[k] for k in ("renderer","digest","tick") if k in state})
        record()
        return state

    record()
    caps = play("capabilities", "--capabilities")
    check(set(required) <= set(caps["backends"]), "missing required backend")
    with tempfile.TemporaryDirectory(prefix="B3D 路線 ") as tmp:
        tmp = Path(tmp)
        trace = tmp/"route.jsonl"
        ref = play("reference", "--headless", "--trace", trace, "--ticks", "36000")
        check(ref["policy"]["status"]=="completed" and ref["renderer"]["backend"]=="none", "reference")
        obs = ref["observation"]
        check(obs["beacon"] and obs["returned"] and obs["rewards"]==1, "mission not completed once")
        check([p["id"] for p in obs["landmarks"]] ==
              ["accepted","fuse","city","tower_parking","tower_entry","completed","harbor"], "route")
        report["landmarks"] = obs["landmarks"]
        shutil.copyfile(trace, out/trace.name)
        report["trace_sha256"] = digest(trace)
        for backend in required:
            frame, save = tmp/(backend+".bmp"), tmp/(backend+".save")
            state = play(backend, "--backend", backend, "--capture", frame, "--replay", trace,
                         "--save", save)
            gfx = state["renderer"]
            check(gfx["backend"]==backend and gfx["device"] and not gfx["fallbacks"], "fallback")
            check(state["replayed"] and state["saved"] and gfx["frames"]>1, "incomplete replay")
            check(state["digest"]==ref["digest"] and state["tick"]==ref["tick"], "replay divergence")
            check(state["observation"]["landmarks"]==obs["landmarks"], "checkpoint divergence")
            capture = gfx["capture"]
            raw = frame.read_bytes()
            check(raw[:2]==b"BM" and digest(frame)==capture["sha256"] and capture["hud"], "capture")
            check(struct.unpack_from("<ii",raw,18)==(capture["width"],-capture["height"]), "dimensions")
            check(len(set(raw[54::4]))>16, "empty capture")
            shutil.copyfile(frame, out/frame.name)
            shutil.copyfile(save, out/save.name)
            restored = play(backend+"-restore", "--headless", "--load", save, "--ticks", "36000")
            check(restored["loaded"] and restored["digest"]==ref["digest"] and
                  restored["observation"]["rewards"]==1, "restore divergence")
    report["passed"] = True
    record()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("out", type=Path)
    a = parser.parse_args()
    run(a.candidate.resolve(), a.out.resolve())
