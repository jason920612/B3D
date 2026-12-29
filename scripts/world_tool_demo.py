"""用兩個獨立 CLI 階段驗證已安裝的網格工具能隨世界參數重建。"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from demo import ROOT, digest, hashes, require, write_json


SPEC = "city.road-surface@1.2.0"
WORLD = "boulevard"
SOURCE = ROOT / "examples" / "world-tools" / "world.json"
MANIFEST = ROOT / "examples" / "tools" / "road" / "manifest.json"


def measure(executable, folder):
    """從 Blender 讀回實際頂點與面積，避免只核對計畫內的預測值。"""
    probe = """
import bpy, json, pathlib
results = {}
for filename in ('first.blend', 'world.blend'):
    bpy.ops.wm.open_mainfile(filepath=str(pathlib.Path.cwd() / filename),
                             load_ui=False, use_scripts=False)
    obj, = [o for o in bpy.context.scene.objects if o.type == 'MESH'
            and o.get('b3d_world_tool') == 'boulevard/tools/cycleway']
    mesh = obj.data
    coords = [v.co for v in mesh.vertices]
    results[filename] = {
        'id': obj['b3d_world_tool'], 'name': obj.name,
        'local_area_m2': sum(p.area for p in mesh.polygons),
        'local_width_m': max(v.y for v in coords) - min(v.y for v in coords),
        'vertices': len(coords), 'faces': len(mesh.polygons),
        'visible': not obj.hide_render and obj.visible_get(),
        'scale': list(obj.scale),
    }
print('B3D_MEASURE ' + json.dumps(results), flush=True)
"""
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("BLENDER_", "PYTHON"))}
        env.update(BLENDER_USER_RESOURCES=tmp, TEMP=tmp, TMP=tmp, TMPDIR=tmp)
        process = subprocess.run(
            [executable, "--background", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "--python-expr", probe],
            cwd=folder, env=env, capture_output=True, encoding="utf-8", errors="replace",
            timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = [s.removeprefix("B3D_MEASURE ") for s in process.stdout.splitlines()
             if s.startswith("B3D_MEASURE ")]
    require(process.returncode == 0 and len(lines) == 1, process.stdout[-1500:] + process.stderr[-1500:])
    results = json.loads(lines[0])
    for filename, width in (("first.blend", 3), ("world.blend", 6)):
        info = results[filename]
        require(info["visible"], info)
        require(abs(info["local_width_m"] - width) < 0.001, info)
        require(abs(info["local_area_m2"] - 100 * width) < 0.001, info)
    return results


def run(folder):
    workspace = folder / "workspace"
    report = {"workspace": str(workspace), "requests": [], "builds": []}

    def cli(*args):
        command = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if args[:2] != ("workspace", "init"):
            command.extend(["--workspace", str(workspace)])
        proc = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8",
                              env={**os.environ, "PYTHONUTF8": "1"}, timeout=960,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            packet = json.loads(proc.stdout)
        except ValueError as exc:
            raise RuntimeError(f"{args} 缺少有效回覆 {proc.stderr[-1500:]}") from exc
        require(proc.returncode == 0 and packet["success"], packet)
        report["requests"].append({"args": command[3:], "request_id": packet["request_id"]})
        return packet["result"]

    cli("workspace", "init", "Boulevard", "--path", workspace)
    tool = cli("tool", "register", MANIFEST)
    require(tool["spec"] == SPEC, tool)
    cli("tool", "install", SPEC)
    print("已登錄並啟用道路工具，後續終端透過工作空間取得版本與輸入。", flush=True)
    hits = cli("tool", "search", "road")
    require(any(row["spec"] == SPEC and row["active"] for row in hits["items"]), hits)
    info = cli("tool", "inspect", SPEC)
    report.update({"spec": SPEC, "source_sha256": digest(SOURCE), "manifest_sha256": digest(MANIFEST),
                   "tool_digest": info["digest"], "lock": info["lock"]})
    for width, args, filename in ((3, ("--file", SOURCE), "first.blend"),
                                  (6, ("--set", "width_m=6"), "world.blend")):
        plan = cli("world", "plan", WORLD, *args)
        require(not plan["conflicts"], plan["conflicts"])
        lock = plan["lock"]["world_tools"]["cycleway"]
        require(lock["spec"] == SPEC and lock["lock"] == info["lock"], lock)
        require(lock["digest"] == info["digest"] and lock["input"]["width_m"] == width, lock)
        require(abs(lock["area"] - 100 * width) < 0.001, lock)
        if report["builds"]:
            old = report["builds"][0]
            require(old["world_revision"] == cli("inspect", "--target", WORLD)["world_revision"],
                    "規劃改寫了第一版世界")
            require(old["node"]["mesh_digest"] != lock["mesh_digest"], "參數變更未觸發重算")
        task = cli("world", "build", WORLD, "--plan-id", plan["plan_id"])
        require(task["status"] == "succeeded", task)
        snapshot = cli("inspect", "--target", WORLD)
        require(snapshot["parameters"]["width_m"] == width, snapshot["parameters"])
        require(snapshot["lock"]["world_tools"]["cycleway"] == lock, "發布後工具鎖與計畫不符")
        assets = snapshot["artifacts"]
        shutil.copyfile(assets["blend"], folder / filename)
        shutil.copyfile(assets["preview"], folder / ("first.png" if width == 3 else "preview.png"))
        report["builds"].append({
            "width_m": width, "plan_id": plan["plan_id"], "task_id": task["task_id"],
            "node": lock, "artifacts": assets, "sha256": hashes(snapshot),
            "cache": snapshot["cache"], "world_revision": snapshot["world_revision"],
        })
        print(f"世界已發布，路寬 {width} 公尺。", flush=True)
    before, after = report["builds"]
    require(before["world_revision"] != after["world_revision"], "世界版本未更新")
    require(hashes(before) == before["sha256"], "舊版場景或預覽遭改寫")
    require(before["sha256"]["preview"] != after["sha256"]["preview"], "預覽無變化")
    require(report["source_sha256"] == digest(SOURCE) and report["manifest_sha256"] == digest(MANIFEST),
            "世界或工具定義遭改寫")
    report["native"] = measure(after["artifacts"]["engine"]["path"], folder)
    write_json(folder / "report.json", report)
    print(f"Blender 重開驗收完成，成果位於 {folder}", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "demo" / "m5" / "tools")
    destination = parser.parse_args().output.resolve()
    try:
        destination.mkdir(parents=True)
    except FileExistsError:
        destination = Path(tempfile.mkdtemp(prefix="run-", dir=destination))
    run(destination)
