"""以獨立原生程序驗收 M06-A01 至 A04。Python 僅作外部呼叫與證據整理。"""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback


ROOT = Path(__file__).resolve().parents[1]
M6 = ROOT / ".runtime" / "m6"
FIXTURE = {"fixture": "counter", "seed": 17, "step": {"numerator": 1, "denominator": 60}}


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def save(path, document):
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def indexed(items, targets):
    by_target = {item["target"]: item for item in items}
    check(len(items) == len(by_target) and set(by_target) == set(targets), "遺漏或重複的目標")
    return by_target


def at(item, tick, counter):
    check((item["tick"], item["counter"]) == (tick, counter),
          f"預期 tick={tick}, counter={counter}，得到 {item['tick']}, {item['counter']}")


class Verification:
    def __init__(self, exe, directory):
        self.directory = directory
        self.log_lock = threading.Lock()
        stage = directory / "native"
        stage.mkdir()
        self.exe = stage / exe.name
        for path in [exe, *exe.parent.glob("*.dll")]:
            shutil.copy2(path, stage / path.name)
        build = exe.parent / "build-manifest.json"
        if build.is_file():
            shutil.copy2(build, directory / build.name)
        self.env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "SystemDrive", "OS",
                    "PROCESSOR_ARCHITECTURE", "NUMBER_OF_PROCESSORS", "PATHEXT") if k in os.environ}
        self.env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
        self.env["TMP"] = self.env["TEMP"] = str(directory)
        self.hashes = {p.name: digest(p) for p in stage.iterdir()}

    def call(self, name, operation, targets, params=None, *, key=None, expect=0, barrier=None):
        request = {"protocol": "1.0", "request_id": self.case + "-" + name,
                   "workspace": str(self.data), "branch": "main",
                   "operation": "game." + operation, "targets": targets, "parameters": params or {}}
        if key:
            request["options"] = {"idempotency_key": key}
        argv = [str(self.exe), "--root", str(self.data)]
        raw = (json.dumps(request, ensure_ascii=False) + "\n").encode()
        start = time.perf_counter_ns()
        with subprocess.Popen(argv, env=self.env, cwd=self.directory, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                if barrier:
                    barrier.wait(timeout=30)  # 等兩個程序都已建立，才同時送出各自的競寫請求
                sent = time.perf_counter_ns()
                out, err = proc.communicate(raw, timeout=600)
            except BaseException:
                proc.kill()
                proc.communicate()
                raise
        entry = {"request": request, "pid": proc.pid, "argv": argv,
                 "start_ns": start, "sent_ns": sent, "end_ns": time.perf_counter_ns(),
                 "expected_exit": expect, "exit": proc.returncode,
                 "stderr": err.decode("utf-8", "replace")}
        try:
            reply = entry["reply"] = json.loads(out)
        except ValueError:
            entry["invalid_stdout"] = out.decode("utf-8", "replace")
            raise
        finally:
            with self.log_lock, (self.directory / "requests.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(entry, ensure_ascii=False) + "\n")
        codes = expect if isinstance(expect, tuple) else (expect,)
        check(proc.returncode in codes, f"{name} 退出碼 {proc.returncode}，{str(reply)[:500]}")
        check(reply["request_id"] == request["request_id"] and reply["protocol"] == "1.0",
              f"{name} 回覆無法配對")
        check(reply["success"] is (proc.returncode == 0), f"{name} 回覆與退出碼矛盾")
        return reply["result"] if reply["success"] else reply["error"]

    def one(self, name, operation, target, params=None, **kw):
        result = self.call(name, operation, [target], params, **kw)
        return indexed(result["items"], [target])[target]

    def create(self, world):
        item = self.one("create", "runtime.create", world, FIXTURE)
        at(item, 0, 0)
        return item["instance_id"]

    def a01(self):
        build = json.loads((self.directory / "build-manifest.json").read_text(encoding="utf-8-sig"))
        artifacts = {a["name"]: a for a in build["artifacts"]}
        for name, sha in self.hashes.items():
            artifact = artifacts[name]
            check(artifact["sha256"].lower() == sha, name + " 與建置清單不同")
            imports = artifact["imports"]
            check(imports, name + " 缺少相依清單")
            for library in imports:
                check(not library.lower().startswith(("python", "blender", "vulkan", "d3d",
                                                      "dxgi", "opengl", "cuda", "nvcuda")),
                      f"{name} 依賴 {library}")
        for program in ("python.exe", "blender.exe"):
            check(not shutil.which(program, path=self.env["PATH"]), f"測試 PATH 仍有 {program}")
        first = self.create("island")
        second = self.one("clone", "runtime.create", "island", FIXTURE)["instance_id"]
        check(first != second, "相同世界需要獨立實例")
        step = self.one("step", "runtime.step", first, {"expected_tick": 0, "ticks": 60})
        at(step, 60, 60)
        a = self.one("inspect-a", "runtime.inspect", first)
        b = self.one("inspect-b", "runtime.inspect", second)
        at(a, 60, 60)
        at(b, 0, 0)
        check(a["digest"] == step["digest"], "跨程序讀回的摘要不同")
        return {first: a["counter"], second: b["counter"]}

    def a02(self):
        worlds = [f"world-{i:03d}" for i in range(101)]
        scheduler = {"slots": 2, "page_size": 7}
        created = self.call("create", "runtime.create", worlds, dict(FIXTURE, scheduler=scheduler))
        by_world = indexed(created["items"], worlds)
        ids = [by_world[w]["instance_id"] for w in worlds]
        check(len(set(ids)) == 101, "多世界實例 ID 相撞")
        over, cancelled = ids[7], ids[-1]
        cap = 256 * 1024**2
        limits = dict(scheduler, memory_bytes=cap, cancel=[cancelled],
                      demands={over: {"memory_bytes": cap + 1}})
        error = self.call("step", "runtime.step", ids,
                          {"expected_tick": 0, "ticks": 120, "scheduler": limits}, expect=8)
        check(error["code"] == "PARTIAL", "未回報部分成功")
        details = error["details"]
        by_id = indexed(details["items"], ids)
        check(by_id[over]["error"]["code"] == "RESOURCE_EXHAUSTED", "未識別配額不足")
        check(by_id[cancelled]["error"]["code"] == "CANCELLED", "未識別派發前取消")
        metrics = details["metrics"]
        timeline = indexed(metrics["timeline"], ids)
        leases = set()
        changes = []
        for index, target in enumerate(ids):
            row = timeline[target]
            check(row["page"] == index // 7, "排程頁次不符")
            if target in (over, cancelled):
                check(row["start_us"] is None and "lease_id" not in row, "排除目標仍取得租約")
                continue
            check(row["start_us"] < row["end_us"] and row["status"] == "succeeded",
                  "缺少有效的執行時間範圍")
            leases.add(row["lease_id"])
            changes.extend([(row["start_us"], 1), (row["end_us"], -1)])
        check(len(leases) == 99, "租約重複或遺漏")
        active = peak = 0
        for _, delta in sorted(changes):
            active += delta
            peak = max(active, peak)
        check(active == 0 and peak == 2, "租約時間軸未正確反映兩槽併行及歸還")
        counts = {k: metrics[k] for k in ("succeeded", "failed", "cancelled")}
        check(counts == {"succeeded": 99, "failed": 1, "cancelled": 1}, counts)
        check(metrics["slots"] == metrics["peak_slots"] == 2, "雙槽調度未生效")
        check(metrics["page_size"] == 7 and metrics["pages"] == 15, "分頁計數錯誤")
        check(0 < metrics["peak_memory_bytes"] <= cap, "配額峰值超限")
        actual = self.call("inspect", "runtime.inspect", ids, {"scheduler": scheduler})
        persisted = indexed(actual["items"], ids)
        for target in ids:
            if target in (over, cancelled):
                at(persisted[target], 0, 0)
            else:
                at(by_id[target], 120, 120)
                at(persisted[target], 120, 120)
                check(by_id[target]["digest"] == persisted[target]["digest"], target)
        return dict(counts, peak_slots=metrics["peak_slots"], pages=metrics["pages"],
                    peak_memory_bytes=metrics["peak_memory_bytes"])

    def a03(self):
        target = self.create("race")
        barrier = threading.Barrier(2)
        step = {"ticks": 60, "expected_tick": 0}

        def compete(key):
            return self.call(key, "runtime.step", [target], step, key=key, expect=(0, 5), barrier=barrier)

        with ThreadPoolExecutor(2) as pool:
            writers = ["writer-a", "writer-b"]
            replies = dict(zip(writers, pool.map(compete, writers)))
        winners = [key for key in writers if "items" in replies[key]]
        check(len(winners) == 1, "競寫必須恰有一人成功")
        winner = winners[0]
        loser = next(key for key in writers if key != winner)
        check(replies[loser]["code"] == "REVISION_CONFLICT", "競寫未回報版本衝突")
        committed = indexed(replies[winner]["items"], [target])[target]
        at(committed, 60, 60)
        before = self.one("before", "runtime.inspect", target, {"include": ["state", "events"]})
        resent = self.one("retry", "runtime.step", target, step, key=winner)
        at(resent, 60, 60)
        failure = self.call("fault", "runtime.step", [target],
                            {"ticks": 1, "expected_tick": 60, "fail_tick": 61}, expect=7)
        check(failure["code"] == "EXECUTION_FAILED", "系統故障應中斷當步")
        details = failure["details"]
        check(details["last_tick"] == 60 and details["failed_tick"] == 61 and
              details["committed"] == 0, "故障提交範圍錯誤")
        after = self.one("after", "runtime.inspect", target, {"include": ["state", "events"]})
        at(after, 60, 60)
        check(committed["digest"] == before["digest"] == resent["digest"] == after["digest"],
              "冪等重送或故障導致狀態變動")
        check(before["state"]["rng"] == after["state"]["rng"] and
              before["event_cursor"] == after["event_cursor"] and before["events"] == after["events"],
              "亂數或事件沒有回滾")
        return {"winner": winner, "tick": after["tick"], "digest": after["digest"],
                "event_cursor": after["event_cursor"], "failed_tick": 61}

    def a04(self):
        target = self.create("replay")
        start = self.one("prelude", "runtime.step", target, {"expected_tick": 0, "ticks": 60})
        snapshot = self.one("save", "snapshot.save", target, {"tick": 60})["snapshot_id"]
        change = {"tick": 73, "source": "ai", "sequence": 1, "target": "counter", "add": 7}
        step = {"expected_tick": 60, "ticks": 60}
        result = self.one("advance", "runtime.step", target, dict(step, inputs=[change]))
        at(result, 120, 127)
        restored = self.one("restore", "snapshot.restore", snapshot)
        branch = restored["instance_id"]
        at(restored, 60, 60)
        check(branch != target and restored["parent_instance_id"] == target and
              restored["fork_tick"] == 60 and restored["digest"] == start["digest"], "分岔起點不符")
        at(self.one("omit", "runtime.step", branch, step), 120, 120)
        params = {"instance_id": target, "end_tick": 120}
        for workers in (1, 4):
            replay = self.one(f"replay-{workers}", "replay.verify", snapshot, dict(params, workers=workers))
            check(replay["passed"] and replay["first_divergence"] is None and
                  replay["counter"] == 127 and replay["external_dispatches"] == 0, "原線重播失敗")
            rows = replay["digests"]
            check([r["tick"] for r in rows] == list(range(60, 121)) and
                  all(r["match"] and r["expected"] == r["actual"] for r in rows) and
                  rows[-1]["actual"] == result["digest"], "逐步比對異常")
        compare = self.one("compare", "replay.verify", snapshot,
                           dict(params, workers=4, compare_instance_id=branch))
        diff = compare["first_divergence"]
        check(not compare["passed"] and compare["external_dispatches"] == 0 and
              diff["tick"] == 73 and diff["field"] == "counter" and
              diff["expected"] == 80 and diff["actual"] == 73, "首次分歧定位不正確")
        original = self.one("original", "runtime.inspect", target)
        check(original["digest"] == result["digest"], "比較修改了原時間線")
        # 主線只有單一輸入。另開同步輸入分支，讓四個工作者確實有可平行處理的分片。
        parallel = self.one("parallel-fork", "snapshot.restore", snapshot)["instance_id"]
        batch = [dict(change, tick=61, sequence=i, add=i) for i in range(8, 0, -1)]
        merged = self.one("parallel-inputs", "runtime.step", parallel,
                          {"expected_tick": 60, "ticks": 1, "inputs": batch, "workers": 1})
        at(merged, 61, 97)
        parallel_replay = self.one("parallel-replay", "replay.verify", snapshot,
                                   {"instance_id": parallel, "end_tick": 61, "workers": 4})
        check(parallel_replay["passed"] and parallel_replay["external_dispatches"] == 0 and
              parallel_replay["digest"] == merged["digest"], "同一步多筆輸入歸約結果不一致")
        return {"snapshot": snapshot, "counter": result["counter"], "workers": [1, 4],
                "branch_counter": 120, "first_divergence": diff, "parallel_digest": merged["digest"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cases = ["A01", "A02", "A03", "A04"]
    parser.add_argument("--exe", type=Path, default=M6 / "build" / "b3d-game.exe")
    parser.add_argument("--out", type=Path, default=M6 / "verify", help="在指定目錄下建立獨立執行資料夾")
    parser.add_argument("--case", nargs="+", choices=cases, default=cases)
    args = parser.parse_args()
    exe = args.exe.resolve(strict=True)
    args.out.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="m6-", dir=args.out.resolve()))
    verify = Verification(exe, out)
    save(out / "manifest.json", {
        "version": 1, "run_id": out.name, "started": datetime.now(timezone.utc).isoformat(),
        "platform": platform.platform(), "machine": platform.machine(), "exe": str(exe),
        "artifacts": verify.hashes, "cases": args.case, "fixture": FIXTURE, "path": verify.env["PATH"],
        "isolation": "本機獨立資料夾與最小 PATH，原生受測程序。未移除實機 GPU 或已安裝軟體。",
        "script_sha256": digest(Path(__file__)), "spec_sha256": digest(ROOT / "docs/game/M06.md"),
    })
    report = {"passed": False, "cases": {}, "evidence": "requests.jsonl"}
    print(out, flush=True)
    for case in dict.fromkeys(args.case):
        verify.case = "M06-" + case
        verify.data = out / "artifacts" / verify.case
        verify.data.mkdir(parents=True)
        start = time.monotonic()
        try:
            entry = {"status": "passed", "result": getattr(verify, case.lower())()}
        except Exception:
            entry = {"status": "failed", "traceback": traceback.format_exc()}
            print(entry["traceback"], file=sys.stderr)
        entry["seconds"] = round(time.monotonic() - start, 3)
        report["cases"][verify.case] = entry
        save(out / "summary.json", report)
        print(verify.case, entry["status"], entry["seconds"], "s", flush=True)
    report["passed"] = all(row["status"] == "passed" for row in report["cases"].values())
    save(out / "summary.json", report)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
