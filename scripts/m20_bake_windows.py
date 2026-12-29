"""用解壓版 Windows 編輯器與外接 Blender 實跑 M11。預設不修改解壓內容。"""
import argparse
import json
from pathlib import Path

from m20_bake_common import run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--blender", type=Path, required=True)
    parser.add_argument("--overlay-b3d", action="store_true", help="只在暫存副本套用當前 b3d，報告標記 overlay")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    report = json.dumps(run(args.archive, args.blender, args.overlay_b3d), indent=2, ensure_ascii=False)
    if args.report:
        with args.report.open("x", encoding="utf8") as file:
            file.write(report)
    print(report)

