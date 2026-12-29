"""以同一座路燈和相機切換光強，量測遠離燈具的地面亮度。"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d.m8_exchange import import_asset


def check(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--backends", nargs="+", default=["software"])
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="lamp-", dir=args.output.resolve()))
    src = ROOT / "game/editor/street_lamp.gltf"
    asset = import_asset(src, {"format": "gltf", "dependency_root": str(src.parent)})
    lamp = asset["nodes"]["street_lamp"]
    check(lamp["light"]["intensity"] == 120 and lamp["light"]["unit"] == "cd", lamp)
    report = {"sample_sha256": hashlib.sha256(src.read_bytes()).hexdigest(), "backends": {}}
    options = {}
    if os.name == "nt":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = subprocess.SW_HIDE
        options["startupinfo"] = si

    def run(name, *flags):
        command = [args.binary.resolve(), "--content", content, *flags]
        proc = subprocess.run(command, cwd=base, capture_output=True, timeout=90, **options)
        (base / (name + ".json")).write_bytes(proc.stdout)
        check(proc.returncode == 0, (name, proc.stdout, proc.stderr))
        result = json.loads(proc.stdout)
        check(result["content_sha256"] == hashlib.sha256(content.read_bytes()).hexdigest(), name)
        return result

    for label, cd, y, color, left, channel in (
            ("warm", 120, 29, [1, .5, .1], 680, 2),
            ("cool", 320, 35, [.1, .6, 1], 200, 0)):
        lamp["matrix"][7] = y
        lamp["light"]["color"] = color
        for backend in args.backends:
            frames = []
            for power in (0, cd):
                name = f"{backend}-{label}-{power}"
                lamp["light"]["intensity"] = power
                content = base / (name + ".asset.json")
                content.write_text(json.dumps(asset), encoding="utf-8")
                capture = base / (name + ".bmp")
                result = run(name, "--backend", backend, "--frames", "1", "--capture", capture)
                renderer = result["renderer"]
                check(renderer["backend"] == backend and not renderer["fallbacks"], renderer)
                lights = result["authored_lights"]
                check(len(lights) == int(bool(power)), lights)
                if power:
                    check(lights[0]["position"] == [-10, y, 2.6] and
                          math.isclose(lights[0]["ground_lux"], power / 2.6**2), lights)
                    if backend == args.backends[0]:
                        headless = run(label + "-headless", "--headless")
                        check(headless["authored_lights"] == lights and
                              headless["renderer"]["backend"] == "none", headless)
                raw = capture.read_bytes()
                check(struct.unpack_from("<ii", raw, 18) == (960, -540), name)
                check(hashlib.sha256(raw).hexdigest() == renderer["capture"]["sha256"], name)
                frames.append(raw)
            # 兩處均為地面，避開投影於 x=174 或 786 的燈桿及中央 HUD。
            indexes = [54 + (y0*960 + x)*4 for x in range(left, left+80) for y0 in range(455, 485)]
            delta = [sum(frames[1][i+c]-frames[0][i+c] for i in indexes)/len(indexes) for c in range(3)]
            check(delta[channel] > 2 and delta[channel] > delta[2-channel], (name, delta))
            report["backends"].setdefault(backend, {})[label] = dict(mean_rgb_delta=delta[::-1], lights=lights)
    (base / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(base / "report.json")


if __name__ == "__main__":
    main()
