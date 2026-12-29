"""唯讀驗收 M1 兩版原生場景。使用 python scripts/check_scene.py [demo 目錄]。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def require(valid, reason):
    if not valid:
        raise ValueError(reason)


def snapshot(path, population):
    import bpy

    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    camera = scene.camera
    require(camera and camera.type == "CAMERA", f"{path} 缺少作用中相機")
    homes, groups, residents, tracks = {}, [], set(), set()
    for obj in scene.objects:
        key = obj.get("b3d_id", "")
        if "/homes/" in key:
            require(key not in homes, f"建築 ID 重複 {key}")
            require(obj.type == "MESH" and obj.data.polygons, f"{key} 缺少網格")
            facade = obj.get("facade")
            require(any(p.material_index == 0 for p in obj.data.polygons),
                    f"{key} 沒有面使用外牆材質")
            material = obj.material_slots[0].material
            require(material and material.name == facade, f"{key} 外牆材質不符")
            rgb = material.diffuse_color[:3]
            if material.use_nodes:
                shader = next(n for n in material.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
                rgb = shader.inputs["Base Color"].default_value[:3]
            geometry = tuple(tuple(v.co) for v in obj.data.vertices)
            transform = tuple(tuple(row) for row in obj.matrix_world)
            homes[key] = (facade, rgb, transform, geometry)
        if "resident_ids" in obj:
            ids = json.loads(obj["resident_ids"])
            routes = json.loads(obj["track_ids"])
            require(len(ids) == len(routes) == len(obj.data.vertices), f"{obj.name} 居民與軌跡數不符")
            residents.update(ids)
            tracks.update(routes)
            groups.append(obj)

    west = {f"city/west/homes/lot-{i:02}" for i in range(1, 11)}
    additions = (population - 1000) // 100
    east = {f"city/east/homes/lot-{i:02}" for i in range(1, additions + 1)}
    require(set(homes) == west | east, f"建物不符，差異 {set(homes) ^ (west | east)}")
    facade, (red, green, blue), *_ = homes["city/west/homes/lot-01"]
    require(facade == "blue" and blue > max(red, green), "西區首棟缺少藍牆")
    require(len(residents) == len(tracks) == population, "居民或軌跡 ID 數量錯誤")

    def points(frame):
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        return [v.co.copy() for obj in groups for v in obj.evaluated_get(graph).data.vertices]

    first = points(scene.frame_start)
    later = points(scene.frame_start + 37)
    moved = sum((b - a).length > 1e-6 for a, b in zip(first, later, strict=True))
    require(len(first) == population and moved > 0, "實際求值未觀察到居民移動")
    return homes, {"buildings": len(homes), "camera": camera.name, "residents": len(first),
                   "tracks": len(tracks), "moved": moved, "facade": facade}


def verify(directory):
    import bpy

    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    before, after = [Path(b["artifacts"]["blend"]) for b in report["builds"] if b["world"] == "city"]
    with after.open("rb") as source, (directory / "city.blend").open("rb") as copy:
        require(hashlib.file_digest(source, "sha256").digest() == hashlib.file_digest(copy, "sha256").digest(),
                "交付檔案與第二版建置不同")
    old, initial = snapshot(before, 1000)
    current, final = snapshot(after, 1200)
    require(old.items() <= current.items(), "舊建築 ID、外牆、位置或幾何已改變")
    result = {"blender": bpy.app.version_string, "before": initial, "after": final,
              "preserved": len(old), "added": sorted(current.keys() - old.keys())}
    (directory / "scene-check.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if "--" in sys.argv and "--python" in sys.argv:
        verify(Path(sys.argv[sys.argv.index("--") + 1]))
    else:
        root = Path(__file__).resolve().parents[1]
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("directory", type=Path, nargs="?", default=root / "demo")
        parser.add_argument("--blender", default=os.environ.get("B3D_BLENDER", root / ".runtime/blender/blender.exe"))
        args = parser.parse_args()
        cmd = [args.blender, "--background", "--factory-startup", "--disable-autoexec",
               "--python-exit-code", "1", "--python", Path(__file__).resolve(), "--", args.directory.resolve()]
        run = subprocess.run(cmd, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.returncode:
            sys.stderr.buffer.write(run.stdout + run.stderr)
            sys.exit(run.returncode)
        print((args.directory / "scene-check.json").read_text(encoding="utf-8").strip())
