"""Windows 發行驗收。兩個獨立的 CLI 發行目錄及真正的 Blender GUI。"""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import traceback

from collab_demo import isolated, wait
from demo import ROOT, digest, require, write_json


SCENE = "city_main"
HOME = "city/west/homes/lot-02"


def child(out):
    params = json.loads((out / "config.json").read_text(encoding="utf-8"))
    scratch = Path(params["scratch"])
    external = Path(params["external"])
    probe = scratch / "accept_gui_probe.py"
    bundle = scratch / "共用專案"
    report = {}
    for edition in ("core", "full"):
        app = Path(params[edition])
        manifest = app / "manifest.json"
        if manifest.exists():
            inventory = json.loads(manifest.read_text(encoding="utf-8"))
            require(inventory["edition"] == edition, "版本不一致")
            for item in inventory["files"]:
                path = (app / item["path"]).resolve()
                require(path.is_relative_to(app) and path.stat().st_size == item["size"]
                        and digest(path) == item["sha256"], item["path"])
            checksum = digest(manifest)
        else:
            require(params.get("preview"), "正式驗收需要 manifest.json")
            checksum = None
        folder = scratch / edition
        folder.mkdir()
        cwd = folder / "工作 路徑"
        cwd.mkdir()
        tmp = folder / "tmp"
        tmp.mkdir()
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("B3D_", "BLENDER_", "PYTHON"))}
        env.update(PATH=str(Path(os.environ["SystemRoot"]) / "System32"), TEMP=str(tmp),
                   TMP=str(tmp), TMPDIR=str(tmp), BLENDER_USER_RESOURCES=str(tmp / "prefs"))
        if edition == "core":
            env["B3D_BLENDER"] = str(external)
        expected = external if edition == "core" else app / ".runtime/blender/blender.exe"
        original = digest(expected)
        ws = folder / "工作區"

        def run(cmd, error=None):
            proc = subprocess.run(list(map(str, cmd)), env=env, cwd=cwd,
                                  capture_output=True, timeout=150, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                value = json.loads(proc.stdout)
            except ValueError:
                raise RuntimeError((proc.stdout, proc.stderr)) from None
            if error:
                require(proc.returncode and value["error"]["code"] == error, value)
                return value["error"]
            require(proc.returncode == 0 and value.get("success"), (value, proc.stderr))
            return value["result"]

        def cli(*args, error=None):
            cmd = [app / "b3d.exe", *args, "--json"]
            if args[:2] not in (("workspace", "init"), ("engine", "list")):
                cmd.extend(["--workspace", ws])
            return run(cmd, error)

        info = cli("engine", "list")
        require(Path(info["path"]).samefile(expected), info)
        # 精簡版先建立一份帶城市及立方體的封裝。兩版都另行匯入。
        if edition == "core":
            ws = folder / "建立封裝"
            cli("workspace", "init", "shared", "--path", ws)
            plan = cli("world", "plan", "city", "--file", app / "examples/city/world.json",
                       "--set", "population=200")
            cli("world", "build", "city", "--plan-id", plan["plan_id"])
            cli("scene", "create", "--name", "Desk")
            cli("mesh", "cube", "--scene", "Desk", "--name", "Box", "--size", "2")
            cli("workspace", "export", "--path", bundle)
            ws = folder / "工作區"
        project = cli("workspace", "import", "--path", bundle)
        # 兩版都要能啟動無視窗 Blender，保存並讀回變更。
        original_cube = cli("api", "get", "--scene", "Desk", "--name", "Box")["results"][0]
        cli("mesh", "cube", "--scene", "Desk", "--name", "Second", "--size", "1")
        cube = cli("api", "get", "--scene", "Desk", "--name", "Box")["results"][0]
        require(cube == original_cube and cube["dimensions"] == [2, 2, 2], cube)
        rev = cli("scene", "inspect", "--scene", "Desk")["scene_revision"]
        err = cli("api", "call", "--scene", "Desk", "--name", "Box",
                  "--operator", "screen.screenshot", error="CAPABILITY_UNAVAILABLE")
        require(err["details"]["requires"] == "gui" and err["details"]["alternative"], err)
        require(cli("scene", "inspect", "--scene", "Desk")["scene_revision"] == rev, err)
        status = cli("collab", "status", "--scene", SCENE)
        baseline = digest(status["blend"])
        # 嵌入版 Python 呼叫與 collab.open 同一方法，額外掛入只讀探針。
        launch = run([app / ".runtime/python/python.exe", "-c",
            "import sys,json;from pathlib import Path;from b3d import collab;"
            "v=collab.launch(Path(sys.argv[1]),'city_main','release',probe=Path(sys.argv[2]));"
            "print(json.dumps({'success':True,'result':dict(v,module=collab.__file__)}))",
            ws, probe])
        folder_gui = Path(launch["config"]).parent
        try:
            require(Path(launch["module"]).resolve().is_relative_to(app), launch)
            before = wait(folder_gui / "before.json")
            require(not before["background"] and before["windows"] and
                    Path(before["engine"]).samefile(expected), before)
            result = cli("collab", "edit", "--scene", SCENE, "--object", HOME,
                         "--actor", "cli", "--field", "scale", "--value", "1.35",
                         "--base-revision", status["revision"])
            wait(folder_gui / "status.json", lambda s: s["revision"] == result["revision"])
            (folder_gui / "capture").touch()
            changed = wait(folder_gui / "after.json")
            require(math.isclose(changed["houses"][HOME]["dimensions"][2],
                                 before["houses"][HOME]["dimensions"][2] * 1.35,
                                 rel_tol=1e-5), changed)
            shutil.copyfile(folder_gui / "window.png", out / f"{edition}-gui.png")
        finally:
            (folder_gui / "stop").touch()
        saved = cli("collab", "export", "--scene", SCENE)
        subprocess.run([expected, "--background", "--factory-startup", "--disable-autoexec",
                        saved["blend"], "--python-exit-code", "1", "--python", probe,
                        "--", folder / "metadata.json"], env=env, cwd=cwd, capture_output=True,
                        check=True, timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
        reopened = wait(folder / "reopened.json")
        require(reopened["background"] and changed["houses"] == reopened["houses"], reopened)
        require(digest(expected) == original and digest(status["blend"]) == baseline, "原件變動")
        if checksum:
            require(digest(manifest) == checksum, "發行清單遭到改動")
        shutil.copyfile(saved["blend"], out / f"{edition}.blend")
        report[edition] = {"project": project["workspace_id"], "engine_sha256": original,
            "manifest_sha256": checksum, "ops": ["screen.screenshot", "collab.edit", "collab.export"],
            "edition": edition, "version": info["version"], "box": cube,
            "headless_error": err, "baseline_sha256": baseline, "before": before,
            "observed": changed, "reopened": reopened, "launcher": str(app / "b3d.exe")}
        write_json(out / f"{edition}.json", report[edition])
    for key in ["project", "box", "baseline_sha256"]:
        require(report["core"][key] == report["full"][key], key)
    for key in ["before", "observed", "reopened"]:
        require(report["core"][key]["houses"] == report["full"][key]["houses"], key)
    write_json(out / "report.json", {"passed": True, "cases": ["A02", "ENG-01", "ENG-02"],
                                     "runs": report})


def main():
    if len(sys.argv) == 3 and sys.argv[2].startswith("B3D_A04_"):
        out = Path(sys.argv[1])
        try:
            child(out)
        except Exception:
            (out / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            raise
        return
    parser = argparse.ArgumentParser()
    for edition in ("core", "full"):
        parser.add_argument("--" + edition, type=Path, default=ROOT / ".runtime/m5/stage" / edition)
    parser.add_argument("--external", type=Path, default=ROOT / ".runtime/blender/blender.exe")
    parser.add_argument("--preview", action="store_true", help="僅用於沒有發行清單的開發階段")
    parser.add_argument("--out", type=Path, default=ROOT / "demo/m5/gui")
    config = parser.parse_args()
    out = config.out.resolve()
    try:
        out.mkdir(parents=True)
    except FileExistsError:
        out = Path(tempfile.mkdtemp(prefix="run-", dir=out))
    print(out, flush=True)
    with tempfile.TemporaryDirectory(prefix="B3D_GUI_") as scratch:
        shutil.copyfile(Path(__file__).with_name("accept_gui_probe.py"),
                        Path(scratch) / "accept_gui_probe.py")
        write_json(out / "config.json", dict(core=str(config.core.resolve()),
                   full=str(config.full.resolve()), external=str(config.external.resolve()),
                   scratch=scratch, preview=config.preview))
        isolated(out, Path(__file__).resolve())
    print(out / "report.json")


if __name__ == "__main__":
    main()

