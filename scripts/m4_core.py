"""A11：在隔離工作空間修改、編譯與驗證 Blender C++ 本體。"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from demo import ROOT, require, digest

PATCHES = ROOT / "examples" / "engine" / "core"
HOST = ROOT / ".runtime" / "m4"
MARKER = "B3D_INTENTIONAL_COMPILE_ERROR"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def save(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def write_launcher(out, executable):
    """Bind only the candidate in this run. Never parse the report at launch time."""
    path = Path(executable).resolve(strict=True)
    builds = out / "ws" / ".b3d" / "forge" / "builds"
    build = path.relative_to(builds).parts
    require(len(build) == 3 and re.fullmatch(r"[0-9a-f]{32}", build[0]) and
            build[1:] == ("runtime", "blender.exe"), "候選路徑不在此驗收執行目錄。")
    batch = r"""@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "base=%~dp0"
set "bin=%base%ws\.b3d\forge\builds\BUILD_ID\runtime"
if not exist "%bin%\blender.exe" goto missing
if not exist "%base%road.blend" goto missing
set "scratch=%base%sessions\road-%RANDOM%-%RANDOM%-%RANDOM%"
mkdir "%scratch%\prefs" || goto missing
set "TEMP=%scratch%"
set "TMP=%scratch%"
set "TMPDIR=%scratch%"
set "BLENDER_USER_RESOURCES=%scratch%\prefs"
set "BLENDER_USER_CONFIG="
set "BLENDER_USER_SCRIPTS="
set "BLENDER_USER_DATAFILES="
set "BLENDER_USER_EXTENSIONS="
set "BLENDER_SYSTEM_RESOURCES="
set "BLENDER_SYSTEM_SCRIPTS="
set "BLENDER_SYSTEM_EXTENSIONS="
set "BLENDER_SYSTEM_DATAFILES="
set "BLENDER_SYSTEM_PYTHON="
set "PYTHONHOME="
set "PYTHONPATH="
start "" /d "%bin%" "%bin%\blender.exe" --factory-startup --disable-autoexec "%base%road.blend"
exit /b %errorlevel%
:missing
echo Cannot open the local Blender road demo. Check its files and write permissions.
pause
exit /b 1
""".replace("BUILD_ID", build[0])
    launcher = out / "open-road.cmd"
    if not launcher.exists():
        with launcher.open("x", encoding="ascii", newline="\r\n") as stream:
            stream.write(batch)


class CoreRun:
    """Checkpoint the workflow separately from the compiler's incremental cache."""
    def __init__(self, out, jobs):
        self.out = out
        self.ws = out / "ws"
        self.jobs = jobs
        self.path = out / "report.json"
        self.env = dict(os.environ, PYTHONUTF8="1", B3D_CHANNEL="stable")
        self.data = json.loads(self.path.read_bytes()) if self.path.exists() else {
            "profile": "release", "workspace": str(self.ws), "steps": {}, "attempts": []}
        require(self.data["workspace"] == str(self.ws), "續跑工作空間已變更。")

    def command(self, args):
        return [sys.executable, "-m", "b3d", *map(str, args), "--workspace", str(self.ws), "--json"]

    def record(self, label, args, packet):
        self.data["attempts"].append({"time": datetime.now(timezone.utc).isoformat(),
                                       "action": label, "args": list(map(str, args)), "packet": packet})
        save(self.path, self.data)

    def run(self, label, *args, fail=None, once=True):
        steps = self.data["steps"]
        if once and label in steps:
            return steps[label]
        print(label, flush=True)
        child = subprocess.run(self.command(args), cwd=ROOT, capture_output=True, env=self.env,
                               creationflags=FLAGS)
        if not child.stdout:
            raise RuntimeError(child.stderr.decode("utf-8", "replace"))
        packet = json.loads(child.stdout)
        self.record(label, args, packet)
        if fail:
            require(child.returncode != 0 and not packet["success"] and
                    packet["error"]["code"] == fail, packet)
            item = packet["error"]
        else:
            require(child.returncode == 0 and packet["success"], packet)
            item = packet["result"]
        if once:
            steps[label] = item
            save(self.path, self.data)
        return item

    def prepare(self):
        self.run("init", "workspace", "init", "engine-core", "--path", self.ws)
        official = self.run("official", "engine", "inspect", "official")
        source = self.run("fork", "engine", "fork", "--from", "official", "--name", "lane")
        require(Path(source["origin"]).resolve() == (HOST / "src").resolve(),
                "請使用 .runtime/m4/src 的 Blender 4.5.18 發行來源。")
        require(source["build_id"] == official["build_id"], "基準引擎與來源紀錄不符。")
        broken = self.run("broken", "engine", "source", "--engine", "lane", "--apply",
                          PATCHES / "broken.patch", "--base", source["source_digest"])
        require(source["source_digest"] != broken["source_digest"], "故意錯誤補丁未套用。")
        scene = self.run("scene", "scene", "create", "--name", "Baseline", "--steps",
                         '[{"operation":"mesh.cube","parameters":{"name":"Box","size":2}}]')
        require(scene["source"]["engine"]["build_id"] == official["build_id"], "原版場景鎖不符。")
        return broken

    def build(self, phase, source):
        """A resumable CLI session. Never enter the cache while the bootstrap owns it."""
        steps = self.data["steps"]
        label = phase + "-build"
        if label in steps:
            return steps[label]
        key = phase + "-job"
        if key not in steps:
            require(not (HOST / ".building").exists(), "建置目錄正忙，等待原任務完成後用 --resume 續跑。")
        start = self.run(key, "engine", "build", "lane", "--profile", "release", "--async",
                         "--base", source["source_digest"], "--jobs", self.jobs)
        task = start["task_id"]
        print(f"task get {task}", flush=True)
        while True:
            result = self.run_task_query(task)
            if result["status"] not in {"running", "queued"}:
                break
            time.sleep(5)
        self.record(label, ["task", "get", task], result)
        require(result["locked_source_digest"] == source["source_digest"], "非同步任務來源漂移。")
        try:
            if phase == "broken":
                require(result["status"] == "failed" and result["error"]["code"] == "BUILD_FAILED", result)
                details = result["error"]["details"]
                with Path(details["log"]).open("rb") as reader:
                    diag = next((line for line in reader if MARKER.encode() in line), None)
                require(diag is not None, "編譯失敗的原因並非示範補丁，請先檢查 build.log。")
                item = {"task_id": task, "log": details["log"], "manifest": details["manifest"],
                        "diagnostic": diag.decode("utf-8", "replace").strip()}
            else:
                require(result["status"] == "succeeded", result)
                item = result["result"]
                require(item["profile"] == "release" and item["source_digest"] == source["source_digest"],
                        "候選並非正確來源的 Blender 本體。")
        except (RuntimeError, KeyError, OSError):
            # A terminal environment failure may be retried without re-creating the source branch.
            del steps[key]
            save(self.path, self.data)
            raise
        steps[label] = item
        save(self.path, self.data)
        return item

    def run_task_query(self, task):
        child = subprocess.run(self.command(["task", "get", task]), cwd=ROOT, capture_output=True,
                               env=self.env, creationflags=FLAGS, check=True, timeout=120)
        return json.loads(child.stdout)["result"]

    def finish(self, broken):
        steps = self.data["steps"]
        official = steps["official"]["build_id"]
        self.build("broken", broken)
        require(self.run("still-official", "engine", "list")["build_id"] == official,
                "編譯失敗後穩定通道已變。")
        fixed = self.run("fixed", "engine", "source", "--engine", "lane", "--apply",
                         PATCHES / "fix.patch", "--base", broken["source_digest"])
        delta = self.run("diff", "engine", "source", "--engine", "lane", "--diff")
        require("GeometryNodeB3DRoad" in delta["diff"] and MARKER not in delta["diff"],
                "檢查修正後的 diff 失敗。")
        candidate = self.build("fixed", fixed)
        key = candidate["build_id"]
        require(key != official, "自編譯引擎識別與原版相同。")
        self.run("gate", "engine", "promote", key, "--channel", "stable", "--expected", official,
                 fail="CAPABILITY_UNAVAILABLE")
        test = self.run("test", "engine", "test", key, "--suite", "city-node")
        node = test["checks"]["node_reopen"]
        require(test["passed"] and node["node"] == "GeometryNodeB3DRoad" and
                node["mesh"]["area"] == 252 and node["updated_mesh"]["area"] == 336, node)
        output = self.out / "road.blend"
        if not output.exists():
            shutil.copyfile(test["blend"], output)
        require(digest(output) == digest(test["blend"]), "原生節點作品和測試結果不一致。")
        comparison = self.run("compare", "engine", "compare", "--engines", "official," + key,
                              "--scene", "Baseline")
        require(comparison["equivalent"] and
                [i["capabilities"]["core_road"] for i in comparison["engines"]] == [False, True],
                "兩版幾何不等價或缺少新增的道路能力。")
        if "history" not in steps:
            self.switch(official, key)
        require(digest(steps["scene"]["artifacts"]["blend"]) == steps["scene"]["sha256"],
                "原始場景已變更。")
        write_launcher(self.out, candidate["path"])
        self.data["passed"] = True
        save(self.path, self.data)
        print(f"核心驗收完成 {self.path}", flush=True)

    def switch(self, official, key):
        # Observe a PNG already written by the official build before redirecting new work.
        token = uuid4().hex[:8]
        studio = self.ws / ".b3d" / "studio"
        previous = set(studio.iterdir())
        args = ["render", "animation", "--scene", "Baseline", "--width", "360", "--height", "240",
                "--samples", "24", "--start", "1", "--end", "48", "--format", "png"]
        with subprocess.Popen(self.command(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              env=self.env, cwd=ROOT, creationflags=FLAGS) as active:
            deadline = time.monotonic() + 120
            while active.poll() is None and time.monotonic() < deadline:
                if any(next(d.rglob("*.png"), None) for d in set(studio.iterdir()) - previous):
                    break
                time.sleep(.1)
            else:
                _, err = active.communicate(timeout=180)
                raise RuntimeError("未觀察到原版動畫的首幀。" + err.decode("utf-8", "replace")[-1000:])
            promoted = False
            try:
                self.run("promote", "engine", "promote", key, "--channel", "stable",
                         "--expected", official, once=False)
                promoted = True
                new = self.run("new", "scene", "create", "--name", "New" + token, once=False)
                require(new["source"]["engine"]["build_id"] == key, "新場景沒有使用候選版。")
            finally:
                if promoted:
                    self.run("rollback", "engine", "rollback", "--to", "official", "--channel",
                             "stable", "--expected", key, once=False)
                overlapped = active.poll() is None
                stdout, stderr = active.communicate(timeout=300)
            require(active.returncode == 0, stderr.decode("utf-8", "replace"))
            packet = json.loads(stdout)
            self.record("old-animation", args, packet)
            result = packet["result"]
            require(overlapped and result["source"]["engine"]["build_id"] == official
                    and len(result["results"][0]["files"]) == 48, "原版渲染未完整跨越啟用、回退。")
        pinned = self.run("pinned", "geometry", "road", "--name", "TestRoad", "--scene", "New" + token,
                          "--lanes", "3", "--lane-width", "3.5", "--length", "24", once=False)
        road = pinned["results"][0]
        require((road["area"], road["vertices"], road["faces"]) == (252, 8, 3), road)
        self.data["cli_road"] = pinned
        latest = self.run("latest", "scene", "create", "--name", "Restored" + token, once=False)
        require(pinned["source"]["engine"]["build_id"] == key and
                latest["source"]["engine"]["build_id"] == official, "既有場景鎖或回退驗收失敗。")
        self.run("history", "engine", "history", "--channel", "stable")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true", help="停在含錯來源，等待共用建置目錄可用")
    parser.add_argument("--resume", type=Path, help="沿用此腳本先前建立的執行目錄")
    parser.add_argument("--jobs", type=int, default=12, help="交給 CMake 的並行上限")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs 至少為 1")
    if args.resume:
        out = args.resume.resolve()
        require((out / "report.json").is_file(), "找不到先前的 report.json。")
    else:
        out = ROOT / "demo" / "m4" / "core"
        if out.exists():
            out = Path(tempfile.mkdtemp(dir=out, prefix="run-"))
        else:
            out.mkdir(parents=True)
    print(out, flush=True)
    flow = CoreRun(out, args.jobs)
    broken = flow.prepare()
    if not args.prepare_only:
        flow.finish(broken)


if __name__ == "__main__":
    main()
