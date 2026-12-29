"""A10：由獨立 CLI 用戶端探索、重用及回退道路工具，再用 Blender 重新量測。"""

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4

from demo import ROOT, digest, require, write_json


PACKAGE = ROOT / "examples" / "tools" / "road"
TOOL = "city.road-surface"
SPEC = TOOL + "@1.2.0"


def measure(engine, output):
    """不依賴生成器的面積值，直接從三份已提交的 Blender 檔案讀取幾何。"""
    probe = """
import bpy, json, pathlib
rows = {}
for name in ('road', 'replay', 'district'):
    bpy.ops.wm.open_mainfile(filepath=str(pathlib.Path.cwd()/(name + '.blend')),
                             load_ui=False, use_scripts=False)
    rows[name] = {}
    for obj in bpy.context.scene.objects:
        if obj.type != 'MESH':
            continue
        mesh = obj.data.copy()
        mesh.transform(obj.matrix_world)
        rows[name][obj.name] = dict(vertices=[list(v.co) for v in mesh.vertices],
                                    faces=[list(f.vertices) for f in mesh.polygons],
                                    area=sum(f.area for f in mesh.polygons))
print("B3D_NATIVE " + json.dumps(rows), flush=True)
"""
    sandbox = output / "probe"
    sandbox.mkdir()
    env = dict(os.environ, TEMP=str(sandbox), TMP=str(sandbox), TMPDIR=str(sandbox),
               BLENDER_USER_RESOURCES=str(sandbox / "prefs"))
    process = subprocess.run(
        [engine["path"], "--background", "--factory-startup", "--disable-autoexec",
         "--python-exit-code", "1", "--python-expr", probe],
        cwd=output, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    rows = [line.removeprefix("B3D_NATIVE ") for line in process.stdout.splitlines()
            if line.startswith("B3D_NATIVE ")]
    require(process.returncode == 0 and len(rows) == 1, process.stdout[-1000:] + process.stderr[-1000:])
    result = json.loads(rows[0])
    require(result["road"] == result["replay"], "重建版的幾何與初版不同")
    require(set(result["road"]) == {"Road"}, "第一版應只有一個道路物件")
    require(set(result["district"]) == {"West", "East"}, "工作流應一次發布兩段道路")
    for scene in result.values():
        for obj in scene.values():
            require(len(obj["vertices"]) == 10 and len(obj["faces"]) == 4, obj)
            require(abs(obj["area"] - 60) <= 0.001, obj)
    west, east = (result["district"][part] for part in ("West", "East"))
    shared = set(map(tuple, west["vertices"])) & set(map(tuple, east["vertices"]))
    require(shared == {(10, -3, 0), (10, 3, 0)}, "兩分區接縫錯位")
    return result


def run(out):
    root = out / "workspace"
    report = {"workspace": str(root), "requests": []}

    def cli(operation, target=None, *, denied=False, **params):
        request = {"protocol": "1.0", "request_id": uuid4().hex, "operation": operation,
                   "parameters": params, "workspace": str(root)}
        if target is not None:
            request["targets"] = [str(target)]
        process = subprocess.run(
            [sys.executable, "-m", "b3d", "execute", "--stdin", "--json"],
            input=json.dumps(request), capture_output=True, encoding="utf-8", timeout=180,
            cwd=ROOT, env={**os.environ, "PYTHONUTF8": "1"})
        try:
            packet = json.loads(process.stdout)
        except ValueError as error:
            raise RuntimeError(f"{operation} 未回傳 JSON。{process.stderr[-1500:]}") from error
        require(packet["request_id"] == request["request_id"], packet)
        report["requests"].append({"request": request, "exit": process.returncode})
        if denied:
            require(process.returncode == 4 and not packet["success"]
                    and packet["error"]["code"] == "PERMISSION_DENIED", (operation, packet))
            return packet["error"]
        require(process.returncode == 0 and packet["success"], (operation, packet))
        return packet["result"]

    engine = cli("engine.list")
    require(engine["available"], engine)
    report["engine"] = engine
    cli("workspace.init", name="Roads", path=str(root))
    manifest = PACKAGE / "manifest.json"
    workflow = PACKAGE / "workflow.json"
    report["tests"] = cli("tool.test", file=str(manifest))
    cli("tool.register", file=str(manifest))
    cli("tool.install", SPEC)
    print("道路工具已啟用。另一個 CLI 從登錄庫取得契約及測例。", flush=True)
    hits = cli("tool.search", query="road")
    require(any(item["spec"] == SPEC and item["active"] for item in hits["items"]), hits)
    info = cli("tool.inspect", TOOL)
    sample = info["manifest"]["examples"][0]
    cli("scene.create", name="road")
    first = cli("tool.run", TOOL, input=sample, name="Road", scene="road")
    require(first["lock"] == info["lock"], "執行採用的相依鎖與探索結果不同")
    require(abs(first["mesh"]["area"] - 60) <= 0.001, first["mesh"])
    report["first"] = first
    report["inspection"] = info
    published = cli("scene.inspect", "road")
    source = published["source"]["provenance"]
    require(source["run_id"] == first["run_id"] and source["lock"] == first["lock"],
            "新終端讀不到場景內的原始工具鎖及重播來源")
    original = digest(published["artifacts"]["blend"])

    # 先保存舊版本，再驗證升級後仍能按原始鎖重播。
    newer = out / "upgrade.json"
    raised = deepcopy(info["manifest"])
    raised["version"] = "1.3.0"
    raised["program"]["vertex"][2] = ["+", "start_z", 0.5]
    write_json(newer, raised)
    cli("tool.register", file=str(newer))
    cli("tool.upgrade", TOOL + "@1.3.0")
    upgraded = cli("tool.inspect", TOOL)
    require(upgraded["manifest"]["version"] == "1.3.0", upgraded)
    changed = cli("tool.run", TOOL, input=sample)
    require(all(v[2] == 0.5 for v in changed["mesh"]["vertices"]), "新版道路未升高半公尺")
    report["upgraded"] = changed
    cli("scene.create", name="replay")
    replay = cli("tool.replay", first["run_id"], scene="replay", name="Road")
    require(first["lock"] == replay["lock"], "重播未採用最初的工具版本")
    report["replay"] = replay
    cli("tool.rollback", TOOL, to="1.2.0")
    restored = cli("tool.inspect", TOOL)
    require(restored["digest"] == info["digest"] and restored["lock"] == info["lock"], restored)
    report["versions"] = [stage["manifest"]["version"] for stage in (info, upgraded, restored)]

    cli("scene.create", name="district")
    report["workflow"] = cli("workflow.run", file=str(workflow), input={"width_m": 6}, scene="district")
    forbidden = out / "forbidden.json"
    write_json(forbidden, {**info["manifest"], "version": "2.0.0",
                           "permissions": [*info["manifest"]["permissions"], "network"]})
    cli("tool.register", file=str(forbidden))
    indirect = json.loads(workflow.read_text(encoding="utf-8"))
    indirect["steps"][0]["tool"] = TOOL + "@2.0.0"
    forbidden_flow = out / "forbidden-flow.json"
    write_json(forbidden_flow, indirect)
    report["denied"] = {
        "direct": cli("tool.run", TOOL + "@2.0.0", input=sample, scene="road",
                      name="Forbidden", denied=True),
        "indirect": cli("workflow.run", file=str(forbidden_flow), input={"width_m": 6},
                        scene="road", denied=True),
    }
    report["artifacts"] = {}
    for name in ("road", "replay", "district"):
        state = cli("scene.inspect", name)
        if name == "road":
            require(state["scene_revision"] == published["scene_revision"], "拒絕後場景版本曾變動")
            require(digest(state["artifacts"]["blend"]) == original, "原始道路檔案已變動")
        elif name == "district":
            require(state["source"]["provenance"]["locks"] == report["workflow"]["locks"],
                    "工作流相依鎖未隨場景發布")
        destination = out / (name + ".blend")
        shutil.copyfile(state["artifacts"]["blend"], destination)
        report["artifacts"][name] = {"scene_revision": state["scene_revision"],
                                     "sha256": digest(destination)}
    report["native"] = measure(engine, out)
    write_json(out / "report.json", report)
    print(f"A10 通過，原生網格、版本、權限及接縫證據已保存至 {out}", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "demo" / "m3" / "tools")
    destination = parser.parse_args().output.resolve()
    try:
        destination.mkdir(parents=True)
    except FileExistsError:
        destination = Path(tempfile.mkdtemp(prefix="run-", dir=destination))
    run(destination)
