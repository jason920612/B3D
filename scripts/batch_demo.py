"""用兩個 Blender 背景建置驗證原子發布、跨程序追蹤、分頁及資源上限。"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from demo import ROOT, SOURCE, hashes, require, write_json


def demo(out):
    workspace = out / "workspace"

    def cli(*args, packet=None, local=True):
        command = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if local and packet is None:
            command.extend(["--workspace", str(workspace)])
        result = subprocess.run(
            command, cwd=ROOT, capture_output=True, encoding="utf-8", timeout=120,
            env={**os.environ, "PYTHONUTF8": "1"},
            input=json.dumps(packet) if packet else None,
        )
        require(result.returncode == 0, result.stdout or result.stderr)
        reply = json.loads(result.stdout)
        require(reply["success"], reply)
        return reply["result"]

    cli("workspace", "init", "batch-demo", "--path", workspace, local=False)
    budget = cli("resource", "inspect")
    require(budget["slots"] > 0, budget)
    plans = {}
    steps = []
    for world, population in (("harbour", 200), ("garden", 400)):
        source = json.loads(SOURCE.read_text(encoding="utf-8"))
        source["id"] = world
        source["overrides"] = []
        path = out / f"{world}.json"
        write_json(path, source)
        plan = cli("world", "plan", world, "--file", path, "--set", f"population={population}")
        require(not plan["conflicts"] and plan["engine"]["available"], plan)
        plans[world] = plan
        steps.append({"id": world, "operation": "world.build", "targets": [world],
                      "parameters": {"plan_id": plan["plan_id"]}})

    request = {
        "protocol": "1.0", "request_id": "batch-demo", "workspace": str(workspace),
        "operation": "batch.run", "parameters": {"steps": steps},
        "options": {"async": True, "atomic": True, "idempotency_key": "batch-demo"},
    }
    write_json(out / "request.json", request)
    require(not cli("world", "list")["items"], "建置前已有發布結果")
    accepted = cli("execute", "--stdin", packet=request)
    task_id = accepted["task_id"]
    print(f"追蹤 {task_id}，工作空間 {workspace}", flush=True)
    samples = []
    deadline = time.monotonic() + 900
    while True:
        snapshot = cli("resource", "inspect")
        require(snapshot["active"] <= budget["slots"], snapshot)
        worlds = sorted(w["world_id"] for w in cli("world", "list")["items"])
        require(not worlds or worlds == sorted(plans), "原子批次出現部分發布")
        page = cli("task", "get", task_id, "--limit", "1")
        samples.append({"active": snapshot["active"], "queued": snapshot["queued"],
                        "visible": worlds, "status": page["status"]})
        if page["status"] not in {"queued", "running"}:
            break
        require(time.monotonic() < deadline, f"仍在等待 {task_id}，請從 CLI 續查")
        time.sleep(0.5)

    require(page["status"] == "succeeded", page)
    require(len(page["items"]) == 1 and page["next_cursor"], page)
    second = cli("task", "get", task_id, "--limit", "1", "--cursor", page["next_cursor"])
    require(len(second["items"]) == 1 and not second["next_cursor"], second)
    items = page["items"] + second["items"]
    require(all(i["status"] == "succeeded" for i in items), items)
    require(sorted(i["world_id"] for i in items) == sorted(plans), items)
    require(cli("execute", "--stdin", packet=request)["task_id"] == task_id, "重送後重複派送")
    published = cli("world", "list")
    require(len(published["items"]) == 2, published)
    for world in published["items"]:
        plan = plans[world["world_id"]]
        require(world["summary"] == plan["summary"], world)
        require(world["artifacts"]["engine"]["build_id"] == plan["engine"]["build_id"], world)
        world["sha256"] = hashes(world)
    report = {"workspace": str(workspace), "task_id": task_id, "status": page["status"],
              "budget": budget, "samples": samples, "observed_peak": max(s["active"] for s in samples),
              "page_size": 1, "items": items, "published": published}
    write_json(out / "report.json", report)
    print(f"兩個世界已經發布，報告 {out / 'report.json'}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "demo" / "m2" / "batch")
    destination = parser.parse_args().output.resolve()
    try:
        destination.mkdir(parents=True)
    except FileExistsError:
        destination = Path(tempfile.mkdtemp(prefix="run-", dir=destination))
    demo(destination)
