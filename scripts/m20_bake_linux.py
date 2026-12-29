"""以 Linux 原封編輯器 tar.gz 和外接 Blender 執行 M11 烘焙與讀回。"""
import argparse
import json
from pathlib import Path

from m20_bake_common import run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--blender", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    report = json.dumps(run(args.archive, args.blender, linux=True), indent=2, ensure_ascii=False)
    if args.report:
        with args.report.open("x", encoding="utf8") as file:
            file.write(report)
    print(report)
