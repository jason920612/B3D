"""從空工作空間執行真實 Blender 城市示範。每次 CLI 呼叫都在新程序內完成。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "examples" / "city" / "world.json"
BLUE = "city/west/homes/lot-01"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def hashes(world):
    return {name: digest(world["artifacts"][name]) for name in ("blend", "preview")}


def facades(world, tile):
    return {b["id"]: b["facade"] for b in world["buildings"] if b["tile"] == tile}


def write_json(path, payload):
    with path.open("x", encoding="utf-8") as out:
        json.dump(payload, out, indent=2, ensure_ascii=False)
        out.write("\n")


def demo(out):
    workspace = out / "workspace"
    print(f"工作空間 {workspace}", flush=True)

    def cli(*args, local=True, expect_error=None):
        command = [sys.executable, "-m", "b3d", *map(str, args), "--json"]
        if local:
            command.extend(["--workspace", str(workspace)])
        run = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8",
                             env={**os.environ, "PYTHONUTF8": "1"}, timeout=120)
        try:
            packet = json.loads(run.stdout)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"{args} 未回傳 JSON\n{run.stdout}\n{run.stderr}") from exc
        if expect_error:
            require(run.returncode != 0 and not packet["success"] and
                    packet["error"]["code"] == expect_error, packet)
            return packet["error"]
        require(run.returncode == 0 and packet["success"], packet)
        return packet["result"]

    def inspect(world):
        return cli("inspect", "--target", world)

    def build(world, plan):
        require(not plan["conflicts"], plan["conflicts"])
        accepted = cli("world", "build", world, "--plan-id", plan["plan_id"], "--async")
        task_id = accepted["task_id"]
        print(f"{world} {task_id} 已交由另一程序追蹤", flush=True)
        end = time.monotonic() + 900
        while True:
            task = cli("task", "get", task_id)
            if task["status"] not in ("queued", "running"):
                break
            require(time.monotonic() < end, f"{task_id} 等待逾時，仍可續查")
            time.sleep(1)
        require(task["status"] == "succeeded", task)
        snapshot = inspect(world)
        require(snapshot["summary"] == plan["summary"], "建置與計畫數量不一致")
        report["builds"].append({
            "world": world, "plan_id": plan["plan_id"], "task_id": task_id,
            "base_revision": plan["base_revision"], "revision": snapshot["revision"],
            "world_revision": snapshot["world_revision"], "summary": snapshot["summary"],
            "artifacts": snapshot["artifacts"], "sha256": hashes(snapshot),
            "cache": snapshot["cache"], "changes": snapshot["changes"],
            "affected": plan["affected"], "tiles": snapshot["tiles"],
            "parameters": snapshot["parameters"], "overrides": snapshot["overrides"],
            "lock": snapshot["lock"],
        })
        return snapshot

    engine = cli("engine", "list", local=False)
    require(engine["available"], engine)
    cli("workspace", "init", "demo", "--path", workspace, local=False)
    report = {
        "engine": engine, "python": sys.version, "source_sha256": digest(SOURCE),
        "workspace": str(workspace), "builds": [],
    }
    # 保留來源檔。建立同分支的另一世界，讓兩次城市提交之間有獨立的燈光變更。
    coast = json.loads(SOURCE.read_text(encoding="utf-8"))
    coast["id"] = "coast"
    coast["overrides"] = []
    coast["parameters"]["population"]["value"] = 100
    write_json(out / "coast.json", coast)
    coast0 = build("coast", cli("world", "plan", "coast", "--file", out / "coast.json"))

    old = build("city", cli("world", "plan", "city", "--file", SOURCE))
    west = facades(old, "west")
    require(len(west) == 10 and west[BLUE] == "blue", "原有十棟及藍色外牆不符")
    require(old["summary"]["residents"] == 1000, "原始人口不符")
    growth = cli("world", "plan", "city", "--set", "population=1200")
    require(inspect("city")["world_revision"] == old["world_revision"], "規劃改變了世界")
    light = cli("world", "plan", "coast", "--set", "sun_angle=50")
    coast1 = build("coast", light)
    require(coast1["parameters"]["sun_angle"] == 50, "另一世界仰角不符")
    require(coast0["world_revision"] != coast1["world_revision"], "另一世界沒有更新")
    require(coast1["revision"] != growth["base_revision"], "分支頭沒有前進")
    require(inspect("city")["world_revision"] == old["world_revision"], "城市基準被改動")

    new = build("city", growth)
    require(new["world_revision"] != old["world_revision"], "城市版本沒有更新")
    require(facades(new, "west") == west, "西區棟號或外牆改變")
    require(len(facades(new, "east")) == 2, "東區新增棟數不符")
    require({"west/homes", "west/roads", "west/people", "west/traffic"}
            <= set(new["cache"]["reused"]), "西區下游沒有全部重用")
    require(new["changes"]["added"] == sorted(facades(new, "east")) and
            not new["changes"]["modified"] and not new["changes"]["removed"],
            "差異包含新增東區建築以外的變更")
    require({t["id"]: t["residents"] for t in new["tiles"]} == {"west": 1000, "east": 200},
            "分區人口不符")
    for key, count in {"buildings": 12, "streets": 12, "residents": 1200, "motion": 1200}.items():
        require(new["summary"][key] == count, f"{key} 數量不符")

    empty = cli("world", "plan", "city", "--set", "population=0")
    require(BLUE in json.dumps(empty["conflicts"]), "沒有識別到失去目標的藍色覆寫")
    error = cli("world", "build", "city", "--plan-id", empty["plan_id"],
                expect_error="REVISION_CONFLICT")
    require(inspect("city")["world_revision"] == new["world_revision"], "未保留最後成功版本")
    require(inspect("coast")["world_revision"] == coast1["world_revision"], "另一世界遭到覆蓋")
    for world, record in zip((coast0, old, coast1, new), report["builds"], strict=True):
        require(hashes(world) == record["sha256"], "歷史場景或預覽遭到修改")
    require(digest(SOURCE) == report["source_sha256"], "原始範例被改寫")

    report.update({"west_facades": west, "new_east_facades": facades(new, "east"),
                   "rejected_plan": {"plan_id": empty["plan_id"], "error": error,
                                     "conflicts": empty["conflicts"]}})
    shutil.copyfile(old["artifacts"]["preview"], out / "before.png")
    shutil.copyfile(new["artifacts"]["preview"], out / "preview.png")
    shutil.copyfile(new["artifacts"]["blend"], out / "city.blend")
    write_json(out / "report.json", report)
    print(f"驗收完成，結果保存在 {out}", flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "demo",
                        help="輸出資料夾。如已存在，將建立新的 run 子資料夾。")
    destination = parser.parse_args().output.resolve()
    try:
        destination.mkdir(parents=True)
    except FileExistsError:
        destination = Path(tempfile.mkdtemp(prefix="run-", dir=destination))
    demo(destination)
