"""A04 使用隔離的 Windows 桌面啟動真實 Blender GUI 與兩位 CLI 操作者。"""

import json
from concurrent.futures import ThreadPoolExecutor
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from demo import ROOT, SOURCE, digest, require, write_json


PROBE = ROOT / "scripts" / "collab_probe.py"
HOME = "city/west/homes/lot-02"
SCENE = "city_main"
OTHER = "city/west/homes/lot-03"


def isolated(out, script, timeout=360):
    """將測試程序與其 GUI 子程序放於全新桌面。絕不切換目前的桌面。"""
    import ctypes as c
    from ctypes import wintypes as w

    class Startup(c.Structure):
        _fields_ = [("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR),
                    ("title", w.LPWSTR), ("bounds", w.DWORD * 7), ("flags", w.DWORD),
                    ("show", w.WORD), ("cbReserved", w.WORD), ("reserved2", w.LPVOID),
                    ("handles", w.HANDLE * 3)]

    class Process(c.Structure):
        _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE),
                    ("pid", w.DWORD), ("tid", w.DWORD)]

    user = c.WinDLL("user32", use_last_error=True)
    kernel = c.WinDLL("kernel32", use_last_error=True)
    user.CreateDesktopW.restype = w.HANDLE
    user.CloseDesktop.argtypes = [w.HANDLE]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    kernel.GetExitCodeProcess.argtypes = [w.HANDLE, c.POINTER(w.DWORD)]
    name = "B3D_A04_" + uuid4().hex
    desktop = user.CreateDesktopW(name, None, None, 0, 0x01FF, None)
    if not desktop:
        raise c.WinError(c.get_last_error())
    info = Startup(cb=c.sizeof(Startup), desktop=name, flags=1, show=0)
    child = Process()
    command = c.create_unicode_buffer(subprocess.list2cmdline([sys.executable, script, out, name]))
    try:
        if not kernel.CreateProcessW(sys.executable, command, None, None, False,
                                     subprocess.CREATE_NO_WINDOW, None, str(ROOT),
                                     c.byref(info), c.byref(child)):
            raise c.WinError(c.get_last_error())
        if kernel.WaitForSingleObject(child.process, int(timeout * 1000)) != 0:
            raise TimeoutError("獨立測試桌面逾時")
        rc = w.DWORD()
        if not kernel.GetExitCodeProcess(child.process, c.byref(rc)):
            raise c.WinError(c.get_last_error())
        if rc.value:
            raise RuntimeError(f"驗收失敗，請檢視 {out / 'error.txt'}")
    finally:
        for handle in (child.process, child.thread):
            if handle:
                kernel.CloseHandle(handle)
        user.CloseDesktop(desktop)


def wait(path, check=bool, seconds=45):
    deadline = time.monotonic() + seconds
    latest = None
    while time.monotonic() < deadline:
        error = path.parent / "error.txt"
        if error.exists():
            raise RuntimeError(error.read_text(encoding="utf8"))
        if path.exists():
            latest = json.loads(path.read_text(encoding="utf8"))
            if check(latest):
                return latest
        time.sleep(.15)
    raise TimeoutError(f"等待 {path} 逾時，最後結果 {latest}")


def run(out):
    sys.path.insert(0, str(ROOT))
    from b3d.collab import launch

    workspace = out / "workspace"

    def cli(*args, error=None):
        cmd = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if args[0] == "collab":
            cmd.extend(["--scene", SCENE])
        if args[0] not in ("workspace", "engine"):
            cmd.extend(["--workspace", str(workspace)])
        proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=150)
        packet = json.loads(proc.stdout)
        if error:
            require(proc.returncode and packet["error"]["code"] == error, packet)
            return packet["error"]["details"]
        require(proc.returncode == 0 and packet["success"], packet)
        return packet["result"]

    def edit(actor, revision, target, field, value, **kwargs):
        return cli("collab", "edit", "--actor", actor, "--base-revision", revision,
                   "--object", target, "--field", field, "--value", value, **kwargs)

    engine = cli("engine", "list")
    cli("workspace", "init", "a04", "--path", workspace)
    plan = cli("world", "plan", "city", "--file", SOURCE)
    cli("world", "build", "city", "--plan-id", plan["plan_id"])
    initial = cli("collab", "status")
    source_hash = digest(initial["blend"])
    base = initial["revision"]
    launched = launch(workspace, SCENE, "gui-camera", probe=PROBE)
    directory = Path(launched["config"]).parent
    status = directory / "status.json"
    gui = directory / "gui.json"
    try:
        ready = wait(status)
        require(ready["status"] == "ready" and ready["revision"] == base, ready)
        before = wait(gui)
        require(not before["background"] and before["windows"] > 0, before)
        camera = before["camera"] * 1.05
        stage = directory / "camera.tmp"
        write_json(stage, camera)
        stage.replace(directory / "camera.json")
        wait(status, lambda s: s["revision"] != base)
        with ThreadPoolExecutor(max_workers=2) as pool:
            geometry = pool.submit(edit, "modeler", base, HOME, "scale", 1.25)
            facade = pool.submit(edit, "painter", base, HOME, "facade", "blue")
            geometry.result()
            facade.result()
        common = cli("collab", "status")
        require(not common["conflicts"] and len(common["history"]) == 3, common)
        require({event["base_revision"] for event in common["history"]} == {base}, common)
        require({event["actor"] for event in common["history"]} ==
                {"modeler", "painter", "gui-camera"}, common)
        require(common["fields"][HOME] == {"scale": 1.25, "facade": "blue"} and
                math.isclose(common["fields"]["camera"]["ortho_scale"], 1.05, rel_tol=1e-5), common)
        wait(status, lambda s: s["revision"] == common["revision"])
        synced = wait(gui, lambda g: g["buildings"][HOME]["facade"] == "blue" and
                      math.isclose(g["buildings"][HOME]["scale"][2],
                                   before["buildings"][HOME]["scale"][2] * 1.25, rel_tol=1e-5))
        require(math.isclose(synced["camera"], camera, rel_tol=1e-5), synced)
        edit("modeler", common["revision"], OTHER, "facade", "blue")
        conflict = edit("painter", common["revision"], OTHER, "facade", "#33A966",
                        error="REVISION_CONFLICT")
        pending = cli("collab", "status")["conflicts"]
        require(len(pending) == 1 and pending[0]["conflict_id"] == conflict["conflict_id"]
                and pending[0]["current"] == "blue" and pending[0]["proposed"] == "#33A966", pending)
        resolved = cli("collab", "resolve", "--actor", "lead", "--conflict-id",
                       conflict["conflict_id"], "--choice", "proposed")
        wait(gui, lambda g: g["buildings"][OTHER]["facade"].upper() == "#33A966")
        cli("collab", "undo", "--actor", "lead", "--edit-id", resolved["edit_id"])
        final = cli("collab", "status")
        require(not final["conflicts"] and final["fields"][OTHER]["facade"] == "blue"
                and final["fields"][HOME] == common["fields"][HOME]
                and final["fields"]["camera"] == common["fields"]["camera"], final)
        wait(status, lambda s: s["revision"] == final["revision"])
        observed = wait(gui, lambda g: g["buildings"][OTHER]["facade"] == "blue")
        require(observed["camera"] == synced["camera"] and
                observed["buildings"][HOME] == synced["buildings"][HOME], observed)
    finally:
        (directory / "stop").touch()

    export = cli("collab", "export")
    require(export["revision"] == final["revision"] and
            Path(export["blend"]).resolve() != Path(initial["blend"]).resolve(), export)
    check = out / "reopened.json"
    cmd = [engine["path"], "--background", "--factory-startup", "--disable-autoexec",
           export["blend"], "--python-exit-code", "1", "--python", PROBE, "--", check]
    subprocess.run(cmd, cwd=ROOT, check=True, capture_output=True, timeout=60)
    reopened = wait(check)
    require(reopened["background"] and reopened["buildings"] == observed["buildings"]
            and math.isclose(reopened["camera"], observed["camera"], rel_tol=1e-5), reopened)
    require(source_hash == digest(initial["blend"]), "基準場景被改寫")
    for field, name in (("blend", "city.blend"), ("preview", "preview.png")):
        with Path(export[field]).open("rb") as source, (out / name).open("xb") as target:
            shutil.copyfileobj(source, target)
    write_json(out / "report.json", {
        "case": "A04", "engine": engine["version"], "session_id": launched["session_id"],
        "gui_automation": "Blender GUI timer", "before": before, "source_sha256": source_hash,
        "common_revision": common["revision"], "history": final["history"], "conflict": pending[0],
        "after": observed, "export": export, "verified_in_blender": True,
    })


if __name__ == "__main__":
    if os.name != "nt":
        raise SystemExit("此 GUI 驗收腳本需要 Windows 獨立桌面")
    if len(sys.argv) == 3 and sys.argv[2].startswith("B3D_A04_"):
        import traceback
        out = Path(sys.argv[1])
        try:
            temp = out / "tmp"
            temp.mkdir()
            os.environ.update(TEMP=str(temp), TMP=str(temp), PYTHONUTF8="1")
            run(out)
        except Exception:
            (out / "error.txt").write_text(traceback.format_exc(), encoding="utf8")
            sys.exit(1)
    else:
        out = ROOT / "demo" / "m2" / "collab"
        try:
            out.mkdir(parents=True)
        except FileExistsError:
            out = Path(tempfile.mkdtemp(prefix="run-", dir=out))
        isolated(out, Path(__file__).resolve())
        print(out / "report.json")
