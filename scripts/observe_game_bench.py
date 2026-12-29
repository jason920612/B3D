"""Record concurrent build activity without changing the benchmark or its deadlines."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import re
import subprocess
import sys

import psutil


BUILDERS = {"cl", "link", "ninja", "cmake", "msbuild", "clang", "clang++", "cc1plus",
            "lld", "lld-link", "g++", "gcc", "dxc", "rustc", "cargo", "make"}


def now():
    return datetime.now(timezone.utc).isoformat()


def sample():
    builders = []
    for proc in psutil.process_iter(["name", "pid"]):
        name = (proc.info["name"] or "").lower().removesuffix(".exe")
        if name in BUILDERS:
            builders.append([name, proc.pid])
    return {"utc": now(), "cpu_pct": psutil.cpu_percent(),
            "memory_available": psutil.virtual_memory().available, "builders": builders}


def observe(path, command):
    path.mkdir(parents=True, exist_ok=False)
    meta = {"started": now(), "os": platform.platform(), "cpu": platform.processor(),
            "logical": psutil.cpu_count(), "physical": psutil.cpu_count(logical=False),
            "ram_bytes": psutil.virtual_memory().total, "psutil": psutil.__version__,
            "python": platform.python_version(), "executable": Path(command[0]).name,
            "interval_seconds": 1, "samples": 0, "samples_with_builders": 0,
            "scope": "local diagnostic; sampled process list, excludes guest OS internals",
            "exit_code": None}
    if sys.platform == "win32":
        power = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True)
        guid = re.search(rb"[\da-fA-F]{8}-(?:[\da-fA-F]{4}-){3}[\da-fA-F]{12}", power.stdout)
        meta["power_scheme_guid"] = guid[0].decode("ascii") if guid else None
    manifest = path / "observer.json"
    manifest.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    psutil.cpu_percent()
    with (path / "samples.jsonl").open("x", encoding="utf-8") as log:
        with subprocess.Popen(command) as job:
            while True:
                result = sample()
                print(json.dumps(result), file=log, flush=True)
                meta["samples"] += 1
                meta["samples_with_builders"] += int(bool(result["builders"]))
                try:
                    job.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    pass
            meta.update(exit_code=job.returncode, finished=now())
    manifest.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(manifest.resolve())
    return job.returncode


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    cmd = args.command
    if cmd[:1] == ["--"]:
        cmd = cmd[1:]
    if not cmd:
        parser.error("supply a benchmark command after --")
    sys.exit(observe(args.directory, cmd))
