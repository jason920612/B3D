"""從 Windows 一次驗收已解壓的雙平台路燈編輯、移門及跨平台重播。"""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

import m18_door_cross as cross


HERE = Path(__file__).resolve().parent
OUTPUTS = ("lamp-win", "lamp-linux", "door-edit", "door-linux-wslg", "door-cross")

# WSLg 使用系統 Python 及 Tk。沒有系統 Tk 時，沿用 M18_START 記載的本機副本。
# 路徑均以獨立位置引數傳遞，不交由 shell 展開。
LINUX = r"""
set -eu
if ! python3 -B -c 'import tkinter' 2>/dev/null; then
    tk="$HOME/.cache/b3d-development/m20tk/usr"
    version=$(python3 -B -c 'import sys; print("%d.%d" % sys.version_info[:2])')
    export PYTHONPATH="$tk/lib/python$version:$tk/lib/python$version/lib-dynload"
    export LD_LIBRARY_PATH="$tk/lib/x86_64-linux-gnu"
    export TCL_LIBRARY="$tk/share/tcltk/tcl8.6"
    export TK_LIBRARY="$tk/share/tcltk/tk8.6"
fi
export PYTHONOPTIMIZE=0
exec python3 -B "$@"
"""


def preflight(base, pin):
    for name in OUTPUTS:
        if os.path.lexists(base / name):
            raise FileExistsError(base / name)
    raw = (base / "packages/index.json").read_bytes()
    if sha256(raw).hexdigest() != pin.lower():
        raise ValueError("候選索引與信任摘要不符")
    index = json.loads(raw)
    for platform in ("windows-x64", "linux-x64"):
        for product in ("editor", "player"):
            row, = (p for p in index["packages"]
                    if (p["platform"], p["product"]) == (platform, product))
            folder = base / "離線 測試" / platform / product
            manifest = (folder / "manifest.json").read_bytes()
            if sha256(manifest).hexdigest() != row["manifest_digest"]:
                raise ValueError(f"清單摘要不符 {folder}")
            for item in json.loads(manifest)["files"]:
                path = (folder / item["path"]).resolve(strict=True)
                if not path.is_relative_to(folder):
                    raise ValueError(f"清單路徑超出產品目錄 {path}")
                with path.open("rb") as stream:
                    if file_digest(stream, "sha256").hexdigest() != item["sha256"]:
                        raise ValueError(f"檔案摘要不符 {path}")
    return index["release_id"]


def replay(base, distro):
    # m18_door_cross 的獨立入口固定使用 Ubuntu。只在此呼叫內調整 WSL
    # 的發行版參數，沿用相同的重播、動作、事件及摘要檢查。
    def run(args, **kwargs):
        if args[0] == "wsl.exe":
            if args[1:4] != ["-d", "Ubuntu", "--"]:
                raise ValueError("未知的 WSL 重播命令")
            args = [*args[:2], distro, *args[3:]]
        return subprocess.run(args, **kwargs)

    previous = cross.subprocess
    try:
        cross.subprocess = SimpleNamespace(run=run)
        cross.compare(base)
    finally:
        cross.subprocess = previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--distro", default="Ubuntu")
    args = parser.parse_args()
    if os.name != "nt" or not __debug__:
        parser.error("請在 Windows 使用未停用 assert 的 Python 3.11 以上版本")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", args.index_sha256):
        parser.error("--index-sha256 必須是 64 位十六進位摘要")
    if not args.distro.strip() or args.distro.startswith("-"):
        parser.error("請指定 WSL 發行版名稱")

    base = args.candidate.resolve(strict=True)
    release = preflight(base, args.index_sha256)
    editor = base / "離線 測試"
    win = editor / "windows-x64/editor"
    linux = cross.wsl(editor / "linux-x64/editor")
    env = {**os.environ, "PYTHONOPTIMIZE": "0", "PYTHONUTF8": "1"}
    for script, name in (("m18_lamp.py", "lamp-win"), ("check_m18_door.py", "door-edit")):
        subprocess.run([sys.executable, "-B", HERE / script, win, "--output", base / name],
                       check=True, env=env)
    for script, name in (("m18_lamp.py", "lamp-linux"), ("m20_door_linux.py", "door-linux-wslg")):
        subprocess.run(["wsl.exe", "-d", args.distro, "--exec", "bash", "-c", LINUX,
                        "m20-edit", cross.wsl(HERE / script), linux, "--output", cross.wsl(base / name)],
                       check=True)
    replay(base, args.distro)
    print(json.dumps({"release_id": release, "distro": args.distro,
                      "reports": [f"{name}/report.json" for name in OUTPUTS]}))


if __name__ == "__main__":
    main()
