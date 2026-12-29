"""M4 端到端驗收。從獨立 CLI 工作階段執行原生道路擴充的建置與通道切換。"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import difflib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "demo" / "m4" / "extension"
EXAMPLE = ROOT / "examples" / "engine" / "extension"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FORK = "coastal-road"


def require(value, note):
    if not value:
        raise RuntimeError(note)


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def sha(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def put(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def engine_id(scene):
    return scene["source"]["engine"]["build_id"]


def environment():
    env = dict(os.environ, PYTHONUTF8="1", B3D_WORKER_THREADS="3")
    env.pop("B3D_CHANNEL", None)
    return env


class Journey:
    def __init__(self):
        BASE.parent.mkdir(exist_ok=True, parents=True)
        try:
            BASE.mkdir()
            self.root = BASE
        except FileExistsError:
            self.root = Path(tempfile.mkdtemp(dir=BASE, prefix="run-"))
        self.ws = self.root / "workspace"
        self.report = {"profile": "extension", "start": stamp(), "workspace": str(self.ws)}
        self.trace = self.root / "cli.jsonl"
        print(f"Output: {self.root}", flush=True)

    def launch(self, *args):
        cmd = [sys.executable, "-m", "b3d", *args, "--json"]
        if args[:2] != ("workspace", "init"):
            cmd.extend(("--workspace", str(self.ws)))
        return subprocess.Popen(list(map(str, cmd)), cwd=ROOT, env=environment(),
                                creationflags=FLAGS, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def collect(self, process, fail=False):
        raw, err = process.communicate(timeout=900)
        if not raw:
            raise RuntimeError(err.decode("utf8", "replace")[-2000:])
        reply = json.loads(raw.decode("utf8"))
        with self.trace.open("a", encoding="utf8") as stream:
            record = dict(at=stamp(), args=process.args[3:], exit=process.returncode, reply=reply)
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
        if fail:
            require(process.returncode and not reply["success"], f"應拒絕 {process.args[3:6]}")
            return reply["error"]
        require(not process.returncode and reply["success"], str(reply.get("error"))[:2400])
        return reply["result"]

    def cli(self, *args, fail=False):
        return self.collect(self.launch(*args), fail)

    def wait_job(self, *args):
        task = self.cli(*args, "--async")["task_id"]
        self.report.setdefault("jobs", []).append(task)
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline:
            state = self.cli("task", "get", task)
            if state["status"] == "succeeded":
                return state["result"]
            require(state["status"] in ("running", "queued"), str(state)[:2400])
            time.sleep(0.6)
        raise TimeoutError(task)

    def patch(self, before, after, digest, filename):
        diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                            "a/road.cpp", "b/road.cpp"))
        path = self.root / filename
        path.write_text(diff, encoding="utf8", newline="\n")
        return self.cli("engine", "source", "--engine", FORK, "--apply", path, "--base", digest)

    def build(self, stable):
        print("1. Fork + negative compile", flush=True)
        snapshot = sha(EXAMPLE / "road.cpp")
        self.cli("engine", "fork", "--from", "official", "--name", FORK, "--path", EXAMPLE)
        origin = self.cli("engine", "source", "--engine", FORK, "--read", "road.cpp")
        base = origin["content"]
        token = "constexpr double bend_gain = 0.5;"
        require(base.count(token) == 1, "示範基準缺少唯一的 bend_gain")
        bad = base.replace(token, "constexpr double bend_gain = B3D_INTENTIONAL_ERROR;")
        good = base.replace(token, "constexpr double bend_gain = 1.0;")
        broken = self.patch(base, bad, origin["source_digest"], "01-intentional.patch")
        fail = self.cli("engine", "build", FORK, "--profile", "extension",
                        "--base", broken["source_digest"], fail=True)
        log = Path(fail["details"]["log"])
        if log.with_name("extension.log").is_file():
            log = log.with_name("extension.log")
        diagnostic = log.read_bytes()
        require(b"B3D_INTENTIONAL_ERROR" in diagnostic and b"road.cpp" in diagnostic,
                "找不到來源檔與刻意加入的 C++ 診斷")
        self.report["failed_build"] = fail
        (self.root / "compiler-error.log").write_bytes(diagnostic)
        require(self.cli("engine", "list")["build_id"] == stable, "故障改變了穩定通道")
        print("2. Repair + native build", flush=True)
        fixed = self.patch(bad, good, broken["source_digest"], "02-repair.patch")
        diff = self.cli("engine", "source", "--engine", FORK, "--diff")
        (self.root / "final.patch").write_text(diff["diff"], encoding="utf8", newline="\n")
        candidate = self.wait_job("engine", "build", FORK, "--profile", "extension",
                                  "--base", fixed["source_digest"])
        require(candidate["source_digest"] == fixed["source_digest"], "候選未使用修正後的來源")
        require(candidate["build_id"] != stable, "候選識別碼與基準相同")
        require(snapshot == sha(EXAMPLE / "road.cpp"), "原始範例發生變化")
        self.report["candidate"] = candidate
        return candidate

    def validate(self, stable, candidate):
        print("3. Gate, save/reopen and same-scene comparison", flush=True)
        denied = self.cli("engine", "promote", candidate, "--channel", "stable", fail=True)
        require(self.cli("engine", "list")["build_id"] == stable, "未驗證版不應生效")
        self.report["pretest_rejection"] = denied
        check = self.wait_job("engine", "test", candidate, "--suite", "city-node")
        require(check["passed"], "未通過道路專項驗收")
        self.report["test"] = check
        diff = self.cli("engine", "compare", "--engines", f"official,{candidate}", "--scene", "Baseline")
        require(diff["equivalent"], "同一基準場景內容不一致")
        require([x["capabilities"]["road"] for x in diff["engines"]] == [False, True],
                "原生操作器的可見性未正確區分")
        self.report["comparison"] = diff

    @contextmanager
    def render(self):
        """等到首張實際產物出現後才切換。來源鎖定以外還須證明渲染跨越切換。"""
        studio = self.ws / ".b3d" / "studio"
        before = set(studio.glob("*/output_*"))
        proc = self.launch("render", "animation", "--scene", "Baseline", "--format", "png",
                           "--start", "1", "--end", "96", "--width", "320", "--height", "200",
                           "--samples", "3")
        evidence = {"pid": proc.pid, "start": stamp()}
        self.report["in_flight"] = evidence
        deadline = time.monotonic() + 180
        try:
            while time.monotonic() < deadline and proc.poll() is None:
                paths = set(studio.glob("*/output_*")) - before
                if any(next(p.glob("*.png"), None) for p in paths):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError("穩定版長任務未產生首幀")

            def sample(label):
                count = sum(len(list(p.glob("*.png"))) for p in paths)
                require(proc.poll() is None and 0 < count < 96, f"切換時未確認任務執行中 ({label})")
                evidence[label] = {"at": stamp(), "frames": count}

            yield sample
        finally:
            result = self.collect(proc)
            files = result["results"][0]["files"]
            require(len(files) == 96 and all(Path(f).is_file() for f in files), "影格序列不完整")
            evidence.update(end=stamp(), engine=engine_id(result), frames=len(files),
                            first=files[0], last=files[-1], source=result["scene_revision"])

    def cutover(self, stable, candidate):
        print("4. Real render across promotion and rollback", flush=True)
        with self.render() as sample:
            sample("before_promotion")
            self.cli("engine", "promote", candidate, "--channel", "stable")
            try:
                active = self.cli("scene", "create", "--name", "Candidate")
                require(engine_id(active) == candidate, "新場景未採候選")
                sample("after_promotion")
            finally:
                self.cli("engine", "rollback", "--channel", "stable", "--to", "official")
            sample("after_rollback")
            restored = self.cli("scene", "create", "--name", "Restored")
            require(engine_id(restored) == stable, "回退後新場景不是原版")
            pinned = self.cli("mesh", "cube", "--scene", "Candidate", "--name", "Pinned")
            require(engine_id(pinned) == candidate, "回退後舊場景未保留建立時的建置")
        require(self.report["in_flight"]["engine"] == stable, "進行中的任務改用候選引擎")
        self.report["history"] = self.cli("engine", "history", "--channel", "stable")
        self.report["engine_ids"] = dict(before=stable, promoted=engine_id(active),
                                         restored=engine_id(restored), pinned=engine_id(pinned))

    def check_road(self):
        """鎖定的舊候選在通道回退後也能從新的 CLI 發現、執行和重開模型。"""
        candidate = self.report["candidate"]["build_id"]
        inspect = self.cli("engine", "inspect", candidate)
        require(inspect["validation"]["passed"], "回退後候選驗收狀態不符")
        query = [{"operation": "api.coverage", "parameters": {"kind": "operator", "query": "b3d_road"}}]
        coverage = self.cli("scene", "run", "--scene", "Candidate", "--steps", json.dumps(query))
        items = coverage["results"][0]["items"]
        require(any(item["identifier"] == "mesh.b3d_road" and item["supported"] for item in items),
                "候選未宣告已支援的道路操作器")
        put(self.root / "coverage.json", coverage)
        shape = ("--name", "Coastline", "--width", "3.2", "--length", "24",
                 "--bend", "3.3", "--segments", "160")
        denied = self.cli("mesh", "road", "--scene", "Restored", *shape, fail=True)
        require(denied["code"] == "CAPABILITY_UNAVAILABLE", "原版未明確回報缺少擴充")
        scene = self.cli("mesh", "road", "--scene", "Candidate", *shape)
        obj = scene["results"][0]
        require(engine_id(scene) == candidate and obj["vertices"] == 322 and obj["faces"] == 160,
                "命令未使用原候選建立預期的道路拓撲")
        read = self.cli("select", "faces", "--scene", "Candidate", "--name", "Coastline",
                        "--direction", "up")
        faces = read["results"][0]["faces"]
        area = sum(face["area"] for face in faces)
        require(len(faces) == 160 and abs(area - 76.8) < 1e-4, "重開道路後的實際面積有誤")
        require(read["scene_revision"] == scene["scene_revision"] and engine_id(read) == candidate,
                "讀取場景時未延續建置鎖")
        self.report["cli_road"] = dict(build_id=candidate, coverage=items, object=obj,
                                       reopened_area=area, revision=read["scene_revision"],
                                       blend=scene["artifacts"]["blend"], baseline=denied["code"])

    def scenic(self, executable):
        print("5. Generate road scene from compiled code", flush=True)
        with tempfile.TemporaryDirectory(dir=self.root) as tmp:
            env = {k:v for k,v in environment().items() if not k.startswith(("BLENDER_", "PYTHON"))}
            env.update(TEMP=tmp, TMP=tmp, TMPDIR=tmp, BLENDER_USER_RESOURCES=tmp)
            cmd = [executable, "--background", "--factory-startup", "--disable-autoexec",
                   "--threads", "6", "--python-exit-code", "1",
                   "--python", ROOT / "scripts" / "m4_demo_scenic.py", "--", self.root]
            with (self.root / "render.log").open("wb") as f:
                subprocess.run(cmd, cwd=tmp, env=env, creationflags=FLAGS,
                               stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                               check=True, timeout=900)
        self.report["scenic"] = json.loads((self.root / "scenic.json").read_text(encoding="utf8"))
        self.report["outputs"] = {n: sha(self.root / n) for n in ("road.blend", "preview.png")}

    def run(self):
        self.cli("workspace", "init", "coast", "--path", self.ws)
        official = self.cli("engine", "list")
        original_digest = sha(official["path"])
        self.cli("scene", "create", "--name", "Baseline")
        old = self.cli("mesh", "cube", "--scene", "Baseline", "--name", "Unit", "--size", "2")
        stable = engine_id(old)
        require(official["build_id"] == stable, "穩定版不一致")
        built = self.build(stable)
        self.validate(stable, built["build_id"])
        self.cutover(stable, built["build_id"])
        self.check_road()
        self.scenic(built["path"])
        require(original_digest == sha(official["path"]), "原始安裝遭到改動")
        require(old["sha256"] == sha(old["artifacts"]["blend"]), "穩定版舊場景遭到改動")
        self.report.update(official_sha256=original_digest, baseline_sha256=old["sha256"],
                           completed=stamp(), passed=True)
        put(self.root / "report.json", self.report)
        print(self.root / "report.json")


if __name__ == "__main__":
    journey = Journey()
    try:
        journey.run()
    except Exception as exc:
        put(journey.root / "failure.json", dict(journey.report, failure=str(exc)))
        raise
