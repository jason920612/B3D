"""三後端物理驗收。原始請求、回覆與逐輪資料寫入新目錄。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import time


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, default=root / ".runtime/m9/check/b3d-game.exe")
    parser.add_argument("--output", type=Path, default=root / ".runtime/m9" / f"run-{time.time_ns()}")
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report = {"build": hashlib.sha256(exe.read_bytes()).hexdigest(),
              "os": platform.platform(), "python": platform.python_version(), "runs": {}}
    for backend in ("sweep", "reference", "block"):
        folder = out / backend
        folder.mkdir()
        env = dict(os.environ, B3D_M9_EXE=str(exe), M9_BACKEND=backend,
                   M9_EVIDENCE_DIR=str(folder), PYTHONIOENCODING="utf-8")
        proc = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".",
                               "-p", "test_m9*.py", "-v"], cwd=root, env=env,
                              capture_output=True, text=True, encoding="utf-8")
        (folder / "tests.txt").write_text(proc.stdout + proc.stderr, encoding="utf-8")
        print(proc.stderr, flush=True)
        report["runs"][backend] = proc.returncode
        (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(out)
    return int(any(report["runs"].values()))


if __name__ == "__main__":
    sys.exit(main())
