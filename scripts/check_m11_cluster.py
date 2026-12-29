"""以獨立暫存世界逐像素比對 M11 的 GPU 分群光照和 CPU 全燈參考。"""
import argparse
import json
import math
from pathlib import Path
import struct
import subprocess
import uuid


def run(exe, root, debug=False):
    root.mkdir(parents=True, exist_ok=False)

    def call(op, args, error=None):
        task = "game_" + uuid.uuid4().hex
        req = dict(protocol="1.0", operation="game." + op, parameters=args, request_id=task, targets=["coast"])
        process = subprocess.run([exe, "--root", root], input=json.dumps(req) + "\n", text=True,
                                 capture_output=True, encoding="utf8", timeout=120)
        if not process.stdout:
            raise RuntimeError(process.returncode, process.stderr)
        response = json.loads(process.stdout)
        (root / (task + ".json")).write_text(json.dumps([req, response], indent=2), encoding="utf8")
        if error:
            assert response["error"]["code"] == error, response
            return
        assert response["success"], response
        return response["result"]

    instance = call("runtime.create", {"fixture": "counter"})["items"][0]["instance_id"]
    view = dict(instance_id=instance, world_id="coast", camera_id="ray8", tick=0)
    white = dict(kind="point", unit="cd", intensity=1, position=[0, 0, 6], shadow=False)
    cone = dict(white, kind="spot", inner_deg=12, outer_deg=25)
    miss = dict(cone, id="a", direction=[0, 0, 1], intensity=500)
    settings = dict(exposure_ev=0, auto_exposure=False, bloom=0)
    args = dict(width=17, height=19, shading="lit", views=[view], planes=["scene_linear_f32"], lighting=settings)
    call("render.capture", dict(args, backend="d3d12", adapter_id="missing"), "CAPABILITY_UNAVAILABLE")
    zero = dict(white, id="zero", position=[0, 0, 4])
    call("render.capture", dict(args, backend="d3d12", lighting=dict(lights=[zero])), "INVALID_ARGUMENT")

    def compare(lights, camera="ray8", width=17, height=19):
        request = dict(args, views=[dict(view, camera_id=camera)], width=width, height=height,
                       lighting=dict(settings, lights=lights))
        gpu = call("render.capture", dict(request, backend="d3d12", debug=debug))
        cpu = call("render.capture", request)
        stats = gpu["items"][0]["cluster"]
        assert gpu["metrics"]["backend"] == "d3d12_clustered"
        assert stats["groups"] and stats["samples"] and stats["dispatches"]
        assert stats["debug"] == debug and stats["validation_errors"] == (0 if debug else None)
        assert stats["culled_group_light_pairs"] > 0, stats

        def linear(result):
            blob = root / result["items"][0]["planes"]["scene_linear_f32"]["path"]
            return list(struct.iter_unpack("<4f", blob.read_bytes()))

        reference, actual = linear(cpu), linear(gpu)
        assert len(reference) == len(actual) == width * height
        worst = 0
        for i, (a, b) in enumerate(zip(reference, actual)):
            for x, y in zip(a, b):
                assert math.isclose(x, y, rel_tol=1e-4, abs_tol=1e-6), (i % width, i // width, a, b)
                worst = max(worst, abs(x-y))
        print(camera, stats, "max_abs", worst)
        i = width * (height // 2) + width // 2
        pixel = call("render.inspect", dict(task_id=gpu["task_id"], pixel=[width // 2, height // 2]))
        assert pixel["layers_backend"] == "cpu_reference"
        assert tuple(pixel["scene_linear"]) == actual[i][:3]
        return actual[i], stats

    for n in [32, 64]:
        lights = [dict(white, id=f"p{i:02}") for i in range(n)]
        red = dict(white, color=[1, 0, 0], id="z", intensity=n)
        center, stats = compare([red, *lights, miss])
        assert stats["peak_group_lights"] >= n + 1
        assert center[1] > 0 and math.isclose(center[0]/center[1], 1+1/.212639, rel_tol=1e-4), center
    mixed = [miss, dict(cone, id="beacon", direction=[0, 0, -1], shadow=True),
             dict(id="sun", kind="directional", direction=[0, 0, -1], unit="lx", intensity=1)]
    mixed += [dict(white, id=f"p{i:02}", shadow=i < 4, shadow_resolution=128) for i in range(32)]
    compare(mixed)
    mixed += [dict(kind="sky", unit="cd/m2", intensity=.01, id="aa"),
              dict(cone, id="bb", direction=[0, 0, -1], inner_deg=120, outer_deg=120)]
    compare(mixed, "main", 65, 37)
    _, stats = compare([miss, dict(white, id="white")], width=193, height=173)
    assert stats["dispatches"] > 1, stats
    print("GPU/CPU agreement passed", root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--debug", action="store_true", help="啟用 D3D12 偵錯層並檢查訊息佇列")
    parser.add_argument("--root", type=Path, default=Path(".runtime/game") / ("m11-gpu-" + uuid.uuid4().hex))
    args = parser.parse_args()
    run(args.exe.resolve(strict=True), args.root.resolve(), args.debug)
