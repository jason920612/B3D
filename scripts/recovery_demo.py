"""A12。使用獨立測試程序中斷提交，不修改正式 CLI 或 Blender 執行檔。"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import cli, store, tasks

EXIT = {"before_commit": 91, "after_commit": 92}
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ENV = dict(os.environ, PYTHONUTF8="1")


def check(value, message):
    if not value:
        raise RuntimeError(message)


def worker(phase, workspace, task_id):
    # 第一個注入點在正式交易的最後一行之後、SQLite commit 之前。
    finish, pump = tasks._finish_candidate, tasks._pump

    def before(db, row):
        finish(db, row)
        if row["task_id"] == task_id and db.in_transaction:
            check(tasks._lookup(db, task_id)["status"] == "succeeded", "未完成暫定發布")
            os._exit(EXIT[phase])

    def after(root, db):
        pump(root, db)
        if not db.in_transaction and tasks._lookup(db, task_id)["status"] == "succeeded":
            os._exit(EXIT[phase])

    if phase == "before_commit":
        tasks._finish_candidate = before
    else:
        tasks._pump = after
    tasks.run(Path(workspace), task_id)
    raise RuntimeError("未觸發指定的中斷點")


def interrupted_cli(phase, args):
    def launch(root, task_id):
        # 等測試工作程序精確到達故障點，立即中斷這個測試用 CLI，丟棄回覆。
        run = subprocess.run([sys.executable, __file__, "worker", phase, str(root), task_id],
                             cwd=ROOT, env=ENV, creationflags=FLAGS, timeout=240)
        check(run.returncode == EXIT[phase], f"故障點未命中 {run.returncode}")
        os._exit(run.returncode)

    tasks._launch = launch
    return cli.main(args)


def digest(path):
    with path.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def demo(out):
    workspace = out / "workspace"

    def call(*args, phase=None):
        prefix = [__file__, "crash", phase] if phase else ["-m", "b3d"]
        command = [sys.executable, *prefix, *args, "--json"]
        if args[0] != "workspace":
            command.extend(["--workspace", str(workspace)])
        run = subprocess.run(command, cwd=ROOT, env=ENV, capture_output=True, encoding="utf-8",
                             creationflags=FLAGS, timeout=300)
        if phase:
            check(run.returncode == EXIT[phase] and not run.stdout,
                  f"程序未在回應前中斷 {run.stdout} {run.stderr}")
            return
        check(run.returncode == 0, run.stdout + run.stderr)
        return json.loads(run.stdout)["result"]

    baseline = call("workspace", "init", "A12", "--path", str(workspace))
    previous = baseline["revision"]
    cases = []
    for phase, population in [("before_commit", 100), ("after_commit", 200)]:
        plan = call("world", "plan", "city", "--file", "examples/city/world.json",
                    "--set", f"population={population}")
        plan_id = plan["plan_id"]
        build = ("world", "build", "city", "--plan-id", plan_id, "--idempotency-key", phase)
        call(*build, phase=phase)

        # 僅查資料庫，避免此時的 task.get 觸發復原。
        with closing(store.connect(workspace)) as db:
            head = store.head(db)
            row = db.execute("SELECT * FROM tasks WHERE idem=?", (phase,)).fetchone()
            task_id = row["task_id"]
            expected = "staged" if phase == "before_commit" else "succeeded"
            check(row["status"] == expected, "失聯後任務狀態不符")
            check((head == previous) == (phase == "before_commit"), "交易可見性錯誤")
            artifacts = json.loads(row["result"])["artifacts"]
            before = {k: digest(Path(artifacts[k])) for k in ("blend", "preview")}
        print(f"{phase} {task_id} {expected}", flush=True)

        replay = call(*build)
        result = call("task", "get", task_id)
        again = call(*build, "--async")
        current = call("inspect", "--target", "city")
        check(all(r["task_id"] == task_id and r["status"] == "succeeded"
                  for r in (replay, result, again)), "重送未沿用原任務")
        check(replay["revision"] == result["revision"] == again["revision"] == current["revision"],
              "重送重複發布")
        check(result["artifacts"] == artifacts and all(
            digest(Path(artifacts[k])) == value for k, value in before.items()), "產物變更")
        ids = [b["id"] for b in current["buildings"]]
        check(len(set(ids)) == len(ids) == population // 100, "物件數或身分異常")
        with closing(store.connect(workspace)) as db:
            rows = db.execute("SELECT parent, revision FROM revisions WHERE plan_id=?", (plan_id,)).fetchall()
            check(len(rows) == 1 and tuple(rows[0]) == (previous, result["revision"]), "版本鏈錯誤")
            check(db.execute("SELECT COUNT(*) FROM tasks WHERE plan_id=?", (plan_id,)).fetchone()[0] == 1,
                  "同計畫出現額外任務")
        cases.append(dict(phase=phase, exit_code=EXIT[phase], status_after_exit=expected,
                          task_id=task_id, plan_id=plan_id, parent=previous, head_after_exit=head,
                          revision=result["revision"], recovered_status=result["status"],
                          publications=len(rows), buildings=ids, engine=artifacts["engine"]["version"],
                          sha256=before))
        previous = result["revision"]
    blends = list((workspace / ".b3d" / "artifacts").rglob("*.blend"))
    check(len(blends) == len(cases), "出現多餘建置檔")
    report = {"passed": True, "workspace": str(workspace), "cases": cases,
              "files": [str(p.relative_to(workspace)) for p in blends]}
    (out / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(out / "report.json")


if __name__ == "__main__":
    if sys.argv[1:2] == ["worker"]:
        worker(*sys.argv[2:])
    elif sys.argv[1:2] == ["crash"]:
        sys.exit(interrupted_cli(sys.argv[2], sys.argv[3:]))
    else:
        out = ROOT / "demo" / "m5" / "recovery"
        out.parent.mkdir(exist_ok=True, parents=True)
        try:
            out.mkdir()
        except FileExistsError:
            out = Path(tempfile.mkdtemp(prefix="run-", dir=out))
        demo(out)
