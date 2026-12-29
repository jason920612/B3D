"""在新目錄測試 Windows x64 原生 M11，保留原始輸出及附件。"""
import argparse
import json
import math
from pathlib import Path
import struct
import subprocess
import uuid


def run(exe, root):
    root.mkdir(parents=True, exist_ok=False)

    def call(operation, parameters, targets=None, error=None, cancel=False):
        task = "game_" + uuid.uuid4().hex
        request = dict(protocol="1.0", request_id=task, operation="game." + operation, parameters=parameters)
        if targets:
            request["targets"] = targets
        if cancel:
            (root / (task + ".cancel")).touch()
        process = subprocess.run([exe, "--root", str(root)], input=json.dumps(request) + "\n",
                                 text=True, encoding="utf8", capture_output=True, timeout=300)
        if not process.stdout:
            raise RuntimeError((process.returncode, process.stderr))
        response = json.loads(process.stdout)
        (root / (task + ".json")).write_text(json.dumps([request, response], indent=2), encoding="utf8")
        if error:
            assert response["error"]["code"] == error, response
            return
        assert response["success"], response
        return response["result"], task

    calibration, _ = call("lighting.validate", {})
    for name in ("A01", "A02", "A03", "A04", "A05_budget"):
        assert calibration["measurements"][name]["passed"], name
    material = {"base_color": [.6, .4, .2], "metallic": .4, "roughness": .5}
    compile_args = dict(material_ids=["rail"], profiles=["G1"], materials={"rail": material})
    candidate = call("material.compile", compile_args)[0]["candidate"]
    created, _ = call("runtime.create", {"fixture": "counter"}, ["coast"])
    view = dict(instance_id=created["items"][0]["instance_id"], world_id="coast", tick=0, camera_id="ray8")
    other = dict(view, camera_id="main")
    settings = dict(bindings={"*": "rail"}, candidate=candidate, exposure_ev=1)
    request = dict(width=64, height=36, views=[view, other], shading="lit", lighting=settings, profile="G1",
                   planes=["scene_linear", "scene_linear_f32", "color", "instance_id", "depth_m",
                           "normal_world", "sky", "motion_valid", "motion_px"])
    result, first = call("render.capture", request, ["coast"])
    item = result["items"][0]
    assert item["ev"] == 1
    assert len(result["items"]) == 2
    def data(plane):
        return (root / item["planes"][plane]["path"]).read_bytes()

    index = 18 * 64 + 32
    assert data("color").startswith(b"\x89PNG")
    assert not any(data("motion_valid"))
    hdr = struct.unpack_from("<4f", data("scene_linear_f32"), 16 * index)
    half = struct.unpack_from("<4e", data("scene_linear"), 8 * index)
    assert hdr[3] == half[3] == 1 and sum(hdr[:3]) > 0
    inspection, _ = call("render.inspect", {"task_id": first, "pixel": [32, 18]})
    assert inspection["layers"][0]["material"] == "rail"
    for i in range(3):
        assert math.isclose(hdr[i], inspection["scene_linear"][i], rel_tol=1e-6)
        assert math.isclose(hdr[i], half[i] * item["scene_linear_scale"], rel_tol=.001)
    moved = dict(settings, offsets_m={"ray/plane": [1, 0, 0]})
    item = call("render.capture", dict(request, views=[view], lighting=moved), ["coast"])[0]["items"][0]
    assert data("motion_valid")[index] == 1
    dx, dy = struct.unpack_from("<ff", data("motion_px"), 8 * index)
    assert math.isclose(dx, -4.5, abs_tol=.001) and abs(dy) < .001, (dx, dy)
    call("render.capture", dict(request, lighting=dict(settings, exposure_ev=-6)), ["coast"], "CANCELLED", True)
    call("material.compile", dict(compile_args, materials={"rail": {"roughness": -1}}), error="MATERIAL_INVALID")
    dark = dict(settings, lights=[], auto_exposure=True, exposure_ev=-3)
    kept = call("render.capture", dict(request, lighting=dark, views=[other]), ["coast"])[0]["items"][0]
    assert kept["ev"] == 1
    cut = call("render.capture", dict(request, lighting=dict(dark, cut=True), views=[view]), ["coast"])[0]["items"][0]
    assert cut["ev"] == -3
    kept = call("render.capture", dict(request, lighting=dark, views=[other]), ["coast"])[0]["items"][0]
    assert kept["ev"] == 1
    bake, bid = call("lighting.validate", dict(fixtures=["exposure"], bake=True, view=other,
                                              width=64, height=36, lighting=settings))
    assert bake["bake"]["items"][0]["texels"] > 0
    replay = dict(request, views=[other], lighting=dict(settings, bake_id=bid))
    assert call("render.capture", replay, ["coast"])[0]["items"][0]["bake_status"] == "applied"
    key = next(entry["draw_key"] for entry in bake["bake"]["items"][0]["mapping"] if "tower" in entry["draw_key"])
    moved = dict(replay["lighting"], offsets_m={key: [3, 0, 0]})
    assert call("render.capture", dict(replay, lighting=moved), ["coast"])[0]["items"][0]["bake_status"] == "invalidated"
    replay["environment"] = {"illuminance_lux": 8}
    assert call("render.capture", replay, ["coast"])[0]["items"][0]["bake_status"] == "invalidated"
    # 固定低解析度只查分批完整性。效能門檻需另以 G1 實測。
    lights = [dict(id="sun", kind="directional", direction=[0, 0, -1], unit="lx", intensity=1),
              dict(id="beacon", kind="spot", position=[0, 0, 6], direction=[0, 0, -1], unit="cd", intensity=1)]
    for i in range(32):
        lights.append(dict(id=f"lamp-{i:02}", kind="point", position=[0, 0, 6], unit="cd", intensity=1,
                           shadow=i < 4, shadow_resolution=128))
    crowded = dict(request, width=9, height=9, views=[view], lighting=dict(settings, lights=lights))
    _, task = call("render.capture", crowded, ["coast"])
    center = call("render.inspect", {"task_id": task, "pixel": [4, 4]})[0]
    terms = center["layers"][0]["lights"]
    assert len(terms) == 34
    assert math.isclose(sum(term["lux"] for term in terms), 1 + 33 / 4, rel_tol=.001), terms
    print("M11 CPU calibration, capture, cancellation, bake and inspect passed", root)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path(".runtime/game/build/b3d-game.exe"))
    parser.add_argument("--output", type=Path, default=Path(".runtime/m11/runs") / uuid.uuid4().hex)
    args = parser.parse_args()
    run(args.exe.resolve(), args.output.resolve())
