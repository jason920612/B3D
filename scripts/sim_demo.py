"""A08 以獨立 CLI 求值、續算、寫入動畫與拍攝同一幀，再重開原生檔核對每個關鍵幀。"""

import argparse
import copy
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from demo import ROOT, digest, require, write_json


SOURCE = ROOT / "examples" / "simulation" / "bounce.json"
SHOT = 80
BLENDER_TOLERANCE = 1e-5
SIM_TOLERANCE = 1e-10
SCENE = "Bounce"


def stage(config):
    """固定位置的雙色軌道，地台上表面對齊求解器的 z = 0。"""
    steps = []

    def add(op, **params):
        steps.append({"operation": op, "parameters": params})

    def block(name, dims, xyz, color, bevel=0):
        add("mesh.cube", name=name, dimensions=dims, location=xyz)
        if bevel:
            add("mesh.bevel", name=name, width=bevel, segments=5)
        add("material.create", name=name + "-finish", color=color, roughness=0.43, object=name)

    block("Background", [100, 100, .1], [0, 0, -.44], "#BACCD9")
    block("Base", [5.7, 2.7, .36], [0, 0, -.21], "#102D48", .09)
    block("Deck", [5.58, 2.56, .08], [0, 0, -.04], "#EBF0F1", .026)
    for body in config["bodies"]:
        sign = 1 if body["position"][1] > 0 else -1
        name = body["name"]
        block(name + "-edge", [5.32, .05, .003], [0, sign * 1.13, 0], body["color"])
        # 一份網格保存每 0.25 公尺的標記，便於對照軌跡。
        points, faces = [], []
        for i in range(-10, 11):
            x, y = i * .25, sign * 1.06
            h = .14 if not i % 4 else .06
            k = len(points)
            points.extend([[x + dx, y - sign * dy, .002]
                           for dx, dy in [(-.011, 0), (.011, 0), (.011, h), (-.011, h)]])
            faces.append(list(range(k, k + 4))[::-sign])
        ticks = name + "-ticks"
        add("mesh.data", name=ticks, vertices=points, faces=faces)
        add("material.create", name=ticks + "-ink", color="#344960", object=ticks)
    add("light.create", name="Key", type="AREA", location=[-3, -4, 7], target=[0, 0, .4],
        size=4.5, energy=730, color="#FFF0DC")
    add("light.create", name="Rim", type="AREA", location=[1, 4, 5], target=[0, 0, .4],
        size=3.0, energy=460, color="#D8EFFF")
    add("world.background", color="#EBF3FF", strength=.48)
    add("camera.create", name="Study", type="ORTHO", location=[7, -9, 5.5],
        target=[0, 0, 1.4], ortho_scale=7.3)
    return steps


def readback(engine, out, expected):
    """在獨立 Blender 程序檢查兩個 .blend 的位置曲線、相機與實際物件座標。"""
    probe = """
import bpy, json, pathlib, numpy as np
base = pathlib.Path.cwd()
data = {}
for label in ("before", "after"):
    bpy.ops.wm.open_mainfile(filepath=str(base / (label+".blend")), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    names = ("Amber","Lagoon")
    tracks = {n:[] for n in names}
    frames = range(scene.frame_start, scene.frame_end+1)
    for n in names:
        obj = scene.objects[n]
        curves = [c for c in obj.animation_data.action.fcurves if c.data_path == "location"]
        assert sorted(c.array_index for c in curves) == [0,1,2]
        assert all([p.co.x for p in c.keyframe_points] == list(frames) for c in curves)
    for f in frames:
        scene.frame_set(f)
        for n in names:
            tracks[n].append(list(scene.objects[n].matrix_world.translation))
    data[label] = {"tracks":tracks, "fps":scene.render.fps / scene.render.fps_base,
                   "camera":[[list(r) for r in scene.camera.matrix_world], scene.camera.data.ortho_scale]}
def pixels(label):
    image = bpy.data.images.load(str(base / (label+".png")))
    values = np.empty(len(image.pixels),dtype=np.float32)
    image.pixels.foreach_get(values)
    return values.reshape(-1,4)[:,:3]
data["changed_pixels"] = int((np.max(np.abs(pixels("before")-pixels("after")), axis=1) > .15).sum())
print("B3D-A08 " + json.dumps(data))
"""
    with tempfile.TemporaryDirectory(dir=out) as temp:
        env = dict(os.environ, TEMP=temp, TMP=temp, TMPDIR=temp, BLENDER_USER_RESOURCES=temp)
        p = subprocess.run([engine["path"], "--background", "--factory-startup", "--disable-autoexec",
                            "--python-exit-code", "1", "--python-expr", probe], env=env, cwd=out,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                           capture_output=True, timeout=150, encoding="utf-8", errors="replace")
    rows = [s.removeprefix("B3D-A08 ") for s in p.stdout.splitlines() if s.startswith("B3D-A08 ")]
    require(p.returncode == 0 and len(rows) == 1, p.stdout[-1200:] + p.stderr[-1200:])
    native = json.loads(rows[0])
    changed_pixels = native.pop("changed_pixels")
    require(changed_pixels > 1000, f"同視角預覽差異不足，請核對 Blender 渲染的影格。{changed_pixels}")
    require(native["before"]["camera"] == native["after"]["camera"], "兩次取景相機不同。")
    errors = {}
    for label, actual in native.items():
        require(actual["fps"] == expected[label]["config"]["fps"], actual["fps"])
        for name, measured in actual["tracks"].items():
            reference = expected[label]["tracks"][name]
            error = max(math.dist(x, y["location"]) for x, y in zip(measured, reference, strict=True))
            require(error <= BLENDER_TOLERANCE, (name, error))
            errors[f"{label}/{name}"] = {"frames": len(reference), "max_distance_m": error}
    return {"tolerance_m": BLENDER_TOLERANCE, "camera": native["after"]["camera"], "tracks": errors,
            "changed_pixels": changed_pixels}


def run(out):
    sys.path.insert(0, str(ROOT))
    from b3d.sim_cache import run as reference
    ws = out / "workspace"

    def cli(*args, local=True):
        cmd = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if local:
            cmd += ["--workspace", str(ws)]
        p = subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, PYTHONUTF8="1"), timeout=360,
                           capture_output=True, encoding="utf-8")
        require(p.returncode == 0, (args, p.stdout[-1500:], p.stderr[-1200:]))
        return json.loads(p.stdout)["result"]

    engine = cli("engine", "list", local=False)
    require(engine["available"], engine)
    cli("workspace", "init", "simulation", "--path", ws, local=False)
    baseline = json.loads(SOURCE.read_text(encoding="utf-8"))
    changed = copy.deepcopy(baseline)
    changed["bodies"][0]["impulses"] = [{"frame": 73, "delta_v": [0, 0, 5]}]
    write_json(out / "impulse.json", changed)
    write_json(out / "solver.json", {**changed, "solver": "symplectic"})
    write_json(out / "stage.json", {"steps": stage(baseline)})
    print(f"A08 模擬工作空間 {ws}", flush=True)

    def solve(path, workers=1, previous=None):
        prev = ["--previous", previous["run_id"]] if previous else []
        return cli("sim", "run", "--file", path, "--workers", workers, *prev)

    before = solve(SOURCE)
    parallel = solve(SOURCE, workers=2)
    after = solve(out / "impulse.json", workers=2, previous=before)
    replay = solve(out / "impulse.json")
    other = solve(out / "solver.json", previous=after)
    comparison = cli("sim", "compare", "--left", after["run_id"], "--right", replay["run_id"],
                     "--tolerance", SIM_TOLERANCE)
    require(before["digest"] == parallel["digest"], "不同程序數的軌跡不一致")
    require(before["digest"] != after["digest"], "輸入變更未生效")
    require(after["digest"] == replay["digest"] and comparison["equal"], comparison)
    require(after["reuse"]["Amber"] == {"first_changed": 73, "resumed_from": 72}, after["reuse"])
    require(after["reuse"]["Lagoon"]["resumed_from"] == baseline["end"], after["reuse"])
    require(all(item["resumed_from"] is None for item in other["reuse"].values()), other["reuse"])
    expected = {"before": reference(baseline), "after": reference(changed)}
    report = {"engine": engine, "workspace": str(ws), "simulation_tolerance": SIM_TOLERANCE,
              "runs": {"baseline": before, "parallel": parallel, "resumed": after,
                       "replay": replay, "solver_change": other}, "comparison": comparison,
              "frame": SHOT, "views": {}}
    cli("scene", "create", "--name", SCENE, "--file", out / "stage.json")
    for label, result in (("before", before), ("after", after)):
        print(f"{label} 轉存關鍵幀，拍攝第 {SHOT} 幀。", flush=True)
        require(expected[label]["digest"] == result["digest"], result)
        info = cli("sim", "inspect", "--run-id", result["run_id"], "--frame", SHOT)
        existing = ["--existing"] if label == "after" else []
        baked = cli("sim", "bake", "--scene", SCENE, "--run-id", result["run_id"], *existing)
        provenance = baked["source"]["provenance"]["simulation"]
        require(provenance["run_id"] == result["run_id"] and provenance["digest"] == result["digest"],
                provenance)
        picture = cli("render", "image", "--scene", SCENE, "--angle", "camera",
                      "--frame", SHOT, "--width", 960, "--height", 720, "--samples", 16)
        blend = baked["artifacts"]["blend"]
        png = picture["results"][0]["path"]
        shutil.copyfile(blend, out / (label + ".blend"))
        shutil.copyfile(png, out / (label + ".png"))
        report["views"][label] = {"scene_revision": baked["scene_revision"], "blend": blend,
                                  "blend_sha256": digest(blend), "png_sha256": digest(png),
                                  "samples": info["samples"], "provenance": provenance}
    old, new = report["views"].values()
    require(digest(old["blend"]) == old["blend_sha256"], "舊版場景被改寫")
    require(old["png_sha256"] != new["png_sha256"], "取景結果無變更")
    require(old["samples"]["Lagoon"] == new["samples"]["Lagoon"], "第二顆球不應受影響")
    report["native"] = readback(engine, out, expected)
    write_json(out / "report.json", report)
    print(f"A08 通過，檢查點 72，續算誤差 {comparison['max_error']}，成果位於 {out}", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "demo" / "m3" / "simulation")
    dest = parser.parse_args().output.resolve()
    try:
        dest.mkdir(parents=True)
    except FileExistsError:
        dest = Path(tempfile.mkdtemp(prefix="run-", dir=dest))
    run(dest)
