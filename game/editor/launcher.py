"""B3D 原生外殼，無參數時由資料夾選擇器開啟工作空間。"""
import argparse
import json
from pathlib import Path
import os
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def sample(workspace,example="lighthouse"):
    # 只有全新路徑可建立示範。兩步均使用標準 CLI 驗證與權限。
    workspace = workspace.resolve()
    if workspace.exists():
        raise FileExistsError(f"請指定不存在的新工作空間。{workspace}")
    model = {"lighthouse":"sample.gltf","street_lamp":"street_lamp.gltf"}[example]
    for args in (["workspace","init",example,"--path",str(workspace)],
                 ["game","asset","import",example,"--path",str(ROOT/"game/editor"/model),
                  "--format","gltf","--workspace",str(workspace),"--idempotency-key",uuid4().hex]):
        task = subprocess.run([sys.executable,"-m","b3d",*args,"--json"], cwd=ROOT,
                              env={**os.environ,"PYTHONPATH":str(ROOT),"PYTHONUTF8":"1",
                                   "PYTHONDONTWRITEBYTECODE":"1"},
                              capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if task.returncode:
            raise RuntimeError((task.stdout or task.stderr).decode("utf8","replace"))


def main():
    from b3d.game_commands_m18 import PANELS
    from game.editor.actions import actions, digest
    parser = argparse.ArgumentParser(prog="b3d-editor")
    parser.add_argument("command", nargs="?", default="open", choices=["open","sample","capabilities","schema"])
    parser.add_argument("operation", nargs="?")
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--example", choices=["lighthouse","street_lamp"], default="lighthouse")
    parser.add_argument("--branch", default="main")
    parser.add_argument("--world", action="append")
    parser.add_argument("--panel", choices=PANELS)
    parser.add_argument("--surface", choices=["standalone","blender"], default="standalone")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    if args.command in ("capabilities","schema"):
        entries = actions(args.panel)
        if args.operation:
            entries = [item for item in entries if item["operation"] == args.operation]
            if not entries:
                parser.error("unknown operation")
        print(json.dumps(dict(panels=PANELS,items=entries,digest=digest(entries))))
        return 0
    if not args.workspace:
        if args.json:
            parser.error("--workspace required")
        if args.command=="open":
            from game.editor.welcome import choose
            if not choose(args):
                return 0
        else:
            from tkinter import filedialog
            selected = filedialog.askdirectory(title="B3D · 選擇範例存放位置")
            if not selected:
                return 0
            args.workspace = Path(selected) / (args.example+"-" + uuid4().hex[:8])
    if args.command=="sample":
        if args.world or args.branch!="main":
            parser.error("sample uses main and the selected example world")
        try:
            sample(args.workspace,args.example)
        except (OSError,RuntimeError) as exc:
            if args.json:
                print(json.dumps({"success":False,"error":{"message":str(exc)}}))
            else:
                from tkinter import messagebox
                messagebox.showerror("B3D",str(exc))
            return 1
        args.world=[args.example]
    from b3d.cli import main as cli
    cmd = ["game","editor","open",*(args.world or ["coast"]), "--surface",args.surface,
           "--panel",args.panel or "level","--workspace",str(args.workspace.resolve()),
           "--branch",args.branch,"--json"]
    return cli(cmd)


if __name__ == "__main__":
    sys.exit(main())
