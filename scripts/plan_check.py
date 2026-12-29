"""A07 與 ENG-03。以實際 CLI 與隔離 Blender GUI 驗證舊版本不會覆寫較新的修改。"""

import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback

from collab_demo import PROBE, SCENE, isolated, wait
from demo import ROOT, SOURCE, digest, hashes, require, write_json


def run(out):
    sys.path.insert(0, str(ROOT))
    from b3d import __version__, collab

    workspace = out / "workspace"

    def cli(*args, conflict=False):
        command = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if args[0] != "workspace":
            command.extend(["--workspace", str(workspace)])
        if args[0] == "collab":
            command.extend(["--scene", SCENE])
        result = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=300)
        packet = json.loads(result.stdout)
        with (out / "cli.jsonl").open("a", encoding="utf8") as stream:
            stream.write(json.dumps({"argv": command[1:], "exit": result.returncode,
                                     "response": packet}, ensure_ascii=False) + "\n")
        if conflict:
            require(result.returncode != 0 and not packet["success"] and
                    packet["error"]["code"] == "REVISION_CONFLICT", packet)
            return packet["error"]
        require(result.returncode == 0 and packet["success"], packet)
        return packet["result"]

    def inspect():
        return cli("inspect", "--target", "city")

    def build(plan):
        cli("world", "build", "city", "--plan-id", plan["plan_id"])
        return inspect()

    def snapshot(world):
        return {k: world[k] for k in ("world_revision", "revision", "parameters", "summary")} | {
            "sha256": hashes(world)}

    cli("workspace", "init", "acceptance", "--path", workspace)
    first = build(cli("world", "plan", "city", "--file", SOURCE))
    initial = snapshot(first)
    require(first["parameters"] == {"population": 1000, "sun_angle": 35}, first["parameters"])
    old = cli("world", "plan", "city", "--set", "population=1200")
    sun = cli("world", "plan", "city", "--set", "sun_angle=50")
    require(old["world_revision"] == sun["world_revision"] == first["world_revision"], old)
    changed = build(sun)
    baseline = snapshot(changed)
    require(changed["parameters"] == {"population": 1000, "sun_angle": 50}, changed["parameters"])
    refusal = cli("world", "build", "city", "--plan-id", old["plan_id"], conflict=True)
    require(snapshot(inspect()) == baseline, "過期人口計畫造成新版本異動")
    fresh = cli("world", "plan", "city", "--set", "population=1200")
    require(fresh["world_revision"] == changed["world_revision"] != old["world_revision"], fresh)
    final = build(fresh)
    require(final["parameters"] == {"population": 1200, "sun_angle": 50} and
            final["summary"]["residents"] == 1200 and final["summary"]["buildings"] == 12,
            final["parameters"])
    require(initial == snapshot(first) and baseline == snapshot(changed), "歷史產物被覆寫")
    report = {"b3d": __version__, "engine": first["engine"], "source_sha256": digest(SOURCE),
              "A07": {"initial": initial, "stale_plan_id": old["plan_id"], "sun_plan_id": sun["plan_id"],
                      "after_sun_change": baseline, "refusal": refusal, "new_plan_id": fresh["plan_id"],
                      "after_replan": snapshot(final), "passed": True}}
    write_json(out / "a07.json", report)

    # 同一個 GUI 相機先由真正的 Blender 計時器改動，再由另一程序基於舊快照修改。
    base = cli("collab", "status")
    session = collab.launch(workspace, SCENE, "gui-designer", probe=PROBE)
    directory = Path(session["config"]).parent
    try:
        gui = directory / "gui.json"
        before = wait(gui)
        require(not before["background"] and before["windows"] > 0, before)
        stage = directory / "camera.tmp"
        write_json(stage, before["camera"] * 1.125)
        stage.replace(directory / "camera.json")
        synced = wait(directory / "status.json", lambda s: s["revision"] != base["revision"])
        error = cli("collab", "edit", "--object", "camera", "--field", "ortho_scale", "--value", 0.75,
                    "--actor", "second-cli", "--base-revision", base["revision"], conflict=True)
        current = cli("collab", "status")
        require(len(current["conflicts"]) == 1 and current["revision"] == synced["revision"], current)
        record = current["conflicts"][0]
        require(record["conflict_id"] == error["details"]["conflict_id"] and
                record["current_actor"] == "gui-designer" and record["actor"] == "second-cli" and
                record["object_id"] == "camera" and record["field"] == "ortho_scale" and
                math.isclose(record["current"], 1.125, rel_tol=2e-6) and record["proposed"] == .75, record)
        require(math.isclose(current["fields"]["camera"]["ortho_scale"], 1.125, rel_tol=2e-6), current)
        keep = cli("collab", "resolve", "--actor", "reviewer", "--conflict-id", record["conflict_id"],
                   "--choice", "current")
        wait(directory / "status.json", lambda s: s["revision"] == keep["revision"])
        after = wait(gui, lambda g: math.isclose(g["camera"], before["camera"] * 1.125, rel_tol=2e-6))
        require(not cli("collab", "status")["conflicts"], "已處理的衝突仍留在待處理清單")
        require(hashes(final) == report["A07"]["after_replan"]["sha256"], "GUI 異動建置原件")
        report["ENG-03"] = {"session": session["session_id"], "gui_windows": before["windows"],
                            "camera_before": before["camera"], "camera_after": after["camera"],
                            "candidate": record, "kept": keep, "passed": True}
    finally:
        (directory / "stop").touch()
    write_json(out / "report.json", report | {"passed": True})


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("此驗收需 Windows 隔離桌面。")
    if len(sys.argv) == 3 and sys.argv[2].startswith("B3D_A04_"):
        folder = Path(sys.argv[1])
        try:
            temp = folder / "tmp"
            temp.mkdir()
            os.environ.update(TEMP=str(temp), TMP=str(temp), TMPDIR=str(temp), PYTHONUTF8="1",
                              BLENDER_USER_RESOURCES=str(temp / "prefs"))
            run(folder)
        except Exception:
            (folder / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            sys.exit(1)
    else:
        folder = ROOT / "demo" / "m5" / "plan"
        try:
            folder.mkdir(parents=True)
        except FileExistsError:
            folder = Path(tempfile.mkdtemp(prefix="run-", dir=folder))
        isolated(folder, Path(__file__).resolve())
        print(folder / "report.json")
