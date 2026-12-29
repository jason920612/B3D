#!/usr/bin/env -S python3 -I -B -X utf8
"""Run the editor's authoring CLI with the caller's cwd and argument vector."""
from pathlib import Path
import runpy
import sys

if sys.argv[0] == "-c":  # Windows passes the launcher's absolute path after -c.
    sys.argv.pop(0)
editor = Path(sys.argv[0]).resolve().parent / "editor"
if not all((editor / "b3d" / name).is_file() for name in ("__init__.py", "__main__.py")):
    sys.exit("b3d: missing editor/b3d beside the CLI launcher")
sys.path.insert(0, str(editor))
runpy.run_module("b3d", run_name="__main__", alter_sys=True)
