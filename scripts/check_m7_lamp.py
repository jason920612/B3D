"""以原生 M07 真實 GPU 的線性灰卡測量 M20-A04 路燈，保留所有請求和附件。"""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import subprocess
import uuid


def fixture(root, color, cd, distance):
    def block(directory, data):
        blob = json.dumps(data, sort_keys=True).encode()
        digest = sha256(blob).hexdigest()
        (root / "assets" / directory / digest).write_bytes(blob)
        return digest

    def node(z, mesh=None, **kwargs):
        return dict(matrix=[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, z, 0, 0, 0, 1],
                    mesh=mesh, parent=None, materials=["gray"] if mesh else [], **kwargs)

    light = dict(type="POINT", kind="point", unit="cd", intensity=cd, color=color)
    camera = dict(type="ORTHO", clip_start=.1, clip_end=20, ortho_scale=2)
    asset = dict(nodes=dict(camera=node(8, camera=camera), card=node(0, "quad"), street_lamp=node(distance, light=light)),
                 meshes=dict(quad=dict(positions=[[-2, -2, 0], [2, -2, 0], [2, 2, 0], [-2, 2, 0]],
                                       indices=[0, 1, 2, 0, 2, 3])),
                 materials=dict(gray=dict(base_color=[.18, .18, .18, 1])), textures={}, proxies={})
    blocks = {kind: {key: block("blocks", dict(kind=kind, value=value)) for key, value in group.items()}
              for kind, group in asset.items()}
    return block("manifests", dict(format="b3d.assets/1", platform="windows-x64", world_id="coast",
                                   requires=["static.triangles/1"], blocks=blocks, sources=[]))


def run(exe, root):
    root.mkdir(parents=True, exist_ok=False)
    for folder in ("blocks", "manifests"):
        (root / "assets" / folder).mkdir(parents=True)

    def call(op, **params):
        req = dict(protocol="1.0", operation="game." + op, request_id="game_" + uuid.uuid4().hex,
                   targets=["coast"], parameters=params)
        proc = subprocess.run([exe, "--root", root], input=json.dumps(req) + "\n", text=True,
                              encoding="utf8", capture_output=True, timeout=60)
        res = json.loads(proc.stdout)
        with (root / "trace.jsonl").open("a", encoding="utf8") as log:
            log.write(json.dumps([req, res]) + "\n")
        assert res["success"], res
        item, = res["result"]["items"]
        assert "error" not in item, item
        return item

    instance = call("runtime.create", fixture="counter")["instance_id"]
    view = dict(world_id="coast", instance_id=instance, camera_id="camera", tick=0)
    rows = []
    for backend in ["d3d12", "vulkan"]:
        def capture(color, cd, distance, shading="preview"):
            manifest = call("render.capture", backend=backend, views=[view], width=9, height=9, shading=shading,
                            planes=["scene_linear"], manifest_digest=fixture(root, color, cd, distance))["manifest"]
            raw = (root / manifest["planes"]["scene_linear"]["path"]).read_bytes()
            return [struct.unpack_from("<4e", raw, 8*i)[:3] for i in (40, 44)]

        baseline = capture([1, 1, 1], 0, 1)
        assert capture([1, .5, .1], 120, 1, "unlit") == capture([.1, .6, 1], 320, 1, "unlit")
        for color, cd in [([1, .5, .1], 120), ([.1, .6, 1], 320)]:
            def luminance(rgb):
                return sum(c*w for c, w in zip(rgb, [.212639, .715169, .072192]))
            for distance in [1, 2, 2.6, 4]:
                samples = capture(color, cd, distance)
                for offset, rgb, dark in zip([0, 8/9], samples, baseline):
                    recovered = [(c-b)*8*math.pi/.18 for c, b in zip(rgb, dark)]
                    expected = cd*distance/math.hypot(distance, offset)**3
                    measured = luminance(recovered)
                    error = abs(measured/expected-1)
                    assert error <= .01, (backend, distance, recovered, expected)
                    for c, v in zip(color, recovered):
                        assert math.isclose(v, c*expected/luminance(color), rel_tol=.01, abs_tol=.18), (rgb, color)
                    rows.append(dict(backend=backend, height_m=distance, offset_m=offset, cd=cd, color=color,
                                     lux=measured, expected_lux=expected, relative_error=error, linear=rgb, baseline=dark))
    (root / "report.json").write_text(json.dumps(rows, indent=2), encoding="utf8")
    print("M07 preview calibrated", len(rows), "max relative error", max(r["relative_error"] for r in rows), root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--root", type=Path, default=Path(".runtime/game") / ("lamp-" + uuid.uuid4().hex))
    args = parser.parse_args()
    run(args.exe.resolve(strict=True), args.root.resolve())
