"""M2 雙城示範。每次操作均由新的 CLI 程序執行，成果保存在全新目錄。"""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from demo import ROOT, SOURCE, digest, hashes, require, write_json


WORLDS = {"harbor": 500, "orchard": 400}
PAINT = "quayside"
JADE = "#159d8b"
GOLD = "#fba923"
ROSE = "#d4506a"
FEATURE = "harbor/west/homes/lot-03"


def check_colors(engine, out, version):
    """重開交付檔並讀取網格外牆實際採用的線性色值，避免只檢查 CLI 回覆。"""
    inspect_scene = """
import bpy, json, pathlib
def srgb(x):
    return round(255 * (12.92*x if x <= .0031308 else 1.055*x**(1/2.4)-.055))
result = {}
for world in ("harbor", "orchard"):
    bpy.ops.wm.open_mainfile(filepath=str(pathlib.Path.cwd()/(world + ".blend")),
                             load_ui=False, use_scripts=False)
    for obj in bpy.context.scene.objects:
        key = obj.get("b3d_id", "")
        if "/homes/" in key and any(face.material_index == 0 for face in obj.data.polygons):
            mat = obj.material_slots[0].material
            result[key] = {"asset": obj.get("b3d_asset_id"), "version": obj.get("b3d_asset_version"),
                           "color": "#" + bytes(srgb(v) for v in mat.diffuse_color[:3]).hex()}
print("B3D-COLORS " + json.dumps(result), flush=True)
"""
    check = subprocess.run(
        [engine["path"], "--background", "--factory-startup", "--disable-autoexec",
         "--python-exit-code", "1", "--python-expr", inspect_scene],
        cwd=out, capture_output=True, timeout=120, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        encoding="utf-8", errors="replace")
    rows = [line.removeprefix("B3D-COLORS ") for line in check.stdout.splitlines()
            if line.startswith("B3D-COLORS ")]
    require(check.returncode == 0 and len(rows) == 1, check.stdout[-1500:] + check.stderr[-1500:])
    colors = json.loads(rows[0])
    for world, color in (("harbor", GOLD), ("orchard", JADE)):
        key = f"{world}/west/homes/lot-02"
        require(colors[key] == {"asset": PAINT, "version": version, "color": color}, colors[key])
    require(colors[FEATURE]["color"] == ROSE, colors[FEATURE])
    return colors


def run(out):
    workspace = out / "workspace"
    print(f"雙城工作空間 {workspace}", flush=True)

    def cli(*args, local=True):
        command = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if local:
            command.extend(["--workspace", str(workspace)])
        response = subprocess.run(
            command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=950,
            env={**os.environ, "PYTHONUTF8": "1"},
        )
        try:
            reply = json.loads(response.stdout)
        except ValueError as exc:
            raise RuntimeError(f"{args} 未回傳 JSON。{response.stderr[-1000:]}") from exc
        require(response.returncode == 0 and reply["success"], (args, reply))
        return reply["result"]

    engine = cli("engine", "list", local=False)
    require(engine["available"], engine)
    cli("workspace", "init", "twins", "--path", workspace, local=False)
    report = {"engine": engine, "workspace": str(workspace), "cities": {}}
    steps = []
    for world, population in WORLDS.items():
        source = json.loads(SOURCE.read_text(encoding="utf-8"))
        source["id"] = world
        source["overrides"][0]["target"] = f"{world}/west/homes/lot-01"
        source["parameters"]["population"]["value"] = population
        path = out / f"{world}.json"
        write_json(path, source)
        plan = cli("world", "plan", world, "--file", path)
        require(not plan["conflicts"], plan["conflicts"])
        steps.append({"id": world, "operation": "world.build", "targets": [world],
                      "parameters": {"plan_id": plan["plan_id"]}})
    jobs = out / "jobs.json"
    write_json(jobs, {"steps": steps})
    ticket = cli("batch", "run", "--file", jobs, "--async", "--atomic")
    print(f"原子批次 {ticket['task_id']} 已受理，切換到獨立 CLI 程序追蹤。", flush=True)
    deadline = time.monotonic() + 900
    while True:
        result = cli("task", "get", ticket["task_id"])
        if result["status"] not in ("running", "queued"):
            break
        require(time.monotonic() < deadline, f"仍可續查 {ticket['task_id']}")
        time.sleep(1)
    require(result["status"] == "succeeded", result)
    require({item["world_id"] for item in result["items"]} == set(WORLDS), result)
    report["batch"] = result
    originals = {}
    for world, count in WORLDS.items():
        original = cli("inspect", "--target", world)
        require(original["summary"]["residents"] == count, original["summary"])
        originals[world] = original
        report["cities"][world] = {
            "summary": original["summary"], "initial_version": original["world_revision"],
            "artifacts": original["artifacts"], "initial_sha256": hashes(original),
        }

    print("兩城的第二棟共用青綠色外牆，僅海港城改為金色。", flush=True)
    paint = cli("asset", "create", PAINT, "--color", JADE)
    report["asset"] = paint
    linked = {}
    for world in WORLDS:
        linked[world] = cli("asset", "link", PAINT, "--mode", "fixed",
                            "--object-id", f"{world}/west/homes/lot-02")
        binding, = linked[world]["bindings"]
        require(binding["version"] == paint["version"] and binding["mode"] == "fixed", binding)
        report["cities"][world]["linked"] = binding
    other = cli("inspect", "--target", "orchard")
    unchanged = hashes(other)
    override = cli("asset", "override", PAINT, "--object-id", "harbor/west/homes/lot-02",
                   "--color", GOLD)
    edited, = override["bindings"]
    require(edited["version"] == paint["version"] and edited["override"].lower() == GOLD, edited)
    report["override"] = edited
    print("另一位操作者將海港城第三棟改成玫瑰紅，再以獨立程序匯出場景。", flush=True)
    before = cli("collab", "status", "--scene", "harbor_main")
    update = cli("collab", "edit", "--scene", "harbor_main", "--actor", "designer",
                 "--object", FEATURE, "--field", "facade", "--value", ROSE,
                 "--base-revision", before["revision"])
    after = cli("collab", "status", "--scene", "harbor_main")
    require(after["fields"][FEATURE]["facade"].lower() == ROSE, after["fields"][FEATURE])
    export = cli("collab", "export", "--scene", "harbor_main")
    require(export["revision"] == update["revision"], export)
    report.update({"collaboration": update, "export": export})

    check = cli("inspect", "--target", "orchard")
    require(other["world_revision"] == check["world_revision"] and hashes(check) == unchanged,
            "海港城的局部編輯意外改動果園城版本或產物")
    for world, original in originals.items():
        info = report["cities"][world]
        require(hashes(original) == info["initial_sha256"], f"{world} 的原始版本曾被改寫")
        info["current_version"] = cli("inspect", "--target", world)["world_revision"]
    files = {"before.png": linked["harbor"]["artifacts"]["preview"],
             "orchard.png": other["artifacts"]["preview"], "orchard.blend": other["artifacts"]["blend"],
             "preview.png": export["preview"], "harbor.blend": export["blend"]}
    for filename, source in files.items():
        shutil.copyfile(source, out / filename)
    report["sha256"] = {name: digest(out / name) for name in files}
    require(report["sha256"]["before.png"] != report["sha256"]["preview.png"], "兩版預覽完全相同")
    report["native_colors"] = check_colors(engine, out, paint["version"])
    write_json(out / "report.json", report)
    print(f"雙城驗收通過，成果位於 {out}", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "demo" / "m2" / "journey",
                        help="已存在時另建 run 子目錄，不覆蓋先前成果。")
    destination = parser.parse_args().output.resolve()
    try:
        destination.mkdir(parents=True)
    except FileExistsError:
        destination = Path(tempfile.mkdtemp(prefix="run-", dir=destination))
    run(destination)
