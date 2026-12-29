"""產生 Windows 可攜編輯器或 Linux 系統 Python 啟動目錄，拒絕覆蓋現有包。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def package(build, output, runtime):
    if output.exists():
        raise FileExistsError(f"請指定新的 --output，已存在 {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        root = Path(temp) / "editor"
        root.mkdir()
        for folder in ("b3d","game/editor"):
            src = ROOT / folder
            for path in src.rglob("*.py"):
                dest = root / path.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path,dest)
        for model in ("sample.gltf","tower_door.gltf","street_lamp.gltf"):
            shutil.copy2(ROOT / "game/editor" / model, root / "game/editor" / model)
        if os.name == "nt":
            app = root / "b3d-editor.exe"
            shutil.copy2(build / app.name, app)
            home = Path(sys.base_prefix)
            python = root / "python"
            python.mkdir()
            for name in ("python.exe","pythonw.exe","LICENSE.txt","python*.dll","vcruntime*.dll"):
                for src in home.glob(name):
                    shutil.copy2(src,python / src.name)
            for folder in ("Lib","DLLs","tcl"):
                shutil.copytree(home / folder, python / folder,
                    ignore=shutil.ignore_patterns("site-packages","__pycache__","*.pyc","*.pdb","*.lib",
                                                 "test","tests","idlelib","ensurepip","turtledemo"))
        else:
            app = root / "b3d-editor"
            app.write_text('#!/bin/sh\nexec python3 -I -B "$(dirname "$0")/game/editor/launcher.py" "$@"\n')
            app.chmod(0o755)
        if runtime:
            native = root / ".runtime/game/build"
            native.mkdir(parents=True)
            shutil.copy2(runtime,native / "b3d-game.exe")
            shaders=runtime.parent/"shaders"
            if shaders.is_dir():
                shutil.copytree(shaders,native/"shaders",ignore=shutil.ignore_patterns("*.pdb","*.d"))
            for mask in ("b3d-island.exe","b3d-island","b3d_*.dll","*.spv","*.dxil","libb3d*.so",
                         "b3d_counter_v1.so","b3d_counter_v2.so",
                         "lua-LICENSE.MIT","nlohmann-json-LICENSE.MIT"):
                for source in runtime.parent.glob(mask):
                    if source.name in ("b3d_counter_bad.dll","libb3d_counter_bad.so"):
                        continue
                    shutil.copy2(source,native / source.name)
        data = subprocess.check_output([str(app), "schema", "game.editor.open", "--json"],cwd=root)
        assert json.loads(data)["items"][0]["operation"] == "game.editor.open"
        root.rename(output)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--build",type=Path,required=True)
    p.add_argument("--output",type=Path)
    p.add_argument("--runtime",type=Path)
    a=p.parse_args()
    dest = (a.output or a.build / "editor-dist").resolve()
    package(a.build.resolve(),dest,a.runtime)
    print(dest)
