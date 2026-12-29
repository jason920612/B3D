"""M5 P13 以兩個引擎實際重開遷移副本，確認 ENG-06 及舊城市的版本鎖。"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from demo import ROOT, digest, require, write_json


def cli(workspace, *args, error=None):
    """每條指令以獨立程序執行，避免共用 Python 記憶體中的引擎選擇。"""
    env = dict(os.environ, PYTHONUTF8="1", B3D_CHANNEL="stable")
    env.pop("B3D_BLENDER", None)
    process = subprocess.run(
        [sys.executable, "-m", "b3d", *map(str, args), "--workspace", str(workspace), "--json"],
        env=env, cwd=ROOT, capture_output=True, timeout=600,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if not process.stdout:
        raise RuntimeError(process.stderr.decode("utf-8", "replace"))
    message = json.loads(process.stdout)
    if error:
        require(process.returncode and not message["success"] and message["error"]["code"] == error,
                (args, message))
        return message["error"]["code"]
    require(process.returncode == 0 and message["success"], (args, message.get("error")))
    return message["result"]


def clone(original, output):
    """只對既有示範執行唯讀攜出。所有後續命令都在新的工作空間執行。"""
    database = original / ".b3d" / "workspace.sqlite3"
    initial = digest(database)
    folder = output / "package"
    source = output / "source"
    saved = cli(original, "workspace", "export", "--path", folder)
    restored = cli(source, "workspace", "import", "--path", folder)
    require(not restored["missing"] and restored["revision"] == saved["revision"], restored)
    require(digest(database) == initial, "原示範的資料庫發生變動")
    return source


def measure(root, scene, name):
    result = cli(root, "select", "faces", "--scene", scene, "--name", name, "--direction", "up")
    faces = result["results"][0]
    return {"id": faces["id"], "area": sum(f["area"] for f in faces["faces"]),
            "faces": len(faces["faces"]), "build_id": result["source"]["engine"]["build_id"]}


def road(output, core):
    output.mkdir()
    evidence = json.loads((core / "report.json").read_bytes())
    require(evidence["passed"] is True, "請先完成 M4 本體驗收。")
    record = evidence["steps"]["fixed-build"]
    original = evidence["cli_road"]
    expected = original["results"][0]
    scene, name = original["scene_id"], expected["name"]
    manifest = Path(record["manifest"]).resolve(strict=True)
    require(manifest.is_relative_to(core / "ws" / ".b3d" / "forge" / "builds"),
            "登錄清單必須位於這次本機 M4 建置目錄。")
    source = clone(core / "ws", output)
    dest = output / "official"
    registered = cli(source, "engine", "register", "--path", manifest)
    require(registered["build_id"] == record["build_id"], "原生引擎的建置識別不符")
    before = cli(source, "scene", "inspect", "--scene", scene)
    require(before["sha256"] == original["sha256"], "與 M4 示範版本不符")
    plan = cli(source, "workspace", "preflight", "--engine", "official")
    entry = next(item for item in plan["items"] if item["scene_id"] == scene)
    require(not plan["compatible"] and plan["can_bake"] and
            "GeometryNodeB3DRoad" in entry["missing_nodes"], entry)
    reject = cli(source, "workspace", "migrate", "--engine", "official", "--path", dest,
                 error="INCOMPATIBLE_ENGINE")
    require(not dest.exists(), "未授權的遷移不應產生副本")
    report = cli(source, "workspace", "migrate", "--engine", "official", "--path", dest,
                 "--allow-bake")
    after = cli(dest, "scene", "inspect", "--scene", scene)
    provenance = after["source"]["provenance"]["migration"]
    target = plan["target"]["build_id"]
    require(provenance["source_revision"] == before["revision"]
            and provenance["source_build_id"] == record["build_id"]
            and provenance["source_sha256"] == before["sha256"]
            and provenance["target_build_id"] == after["source"]["engine"]["build_id"] == target
            and provenance["output_sha256"] == after["sha256"] and provenance["baked"]
            and provenance["losses"], provenance)
    history = cli(dest, "scene", "inspect", "--scene", scene, "--revision", before["revision"])
    require(history["sha256"] == digest(history["artifacts"]["blend"]) == original["sha256"],
            "副本中保存的舊版無法還原")
    new = measure(dest, scene, name)
    rollback = Path(report["rollback"]["workspace"]).resolve()
    require(rollback == source and digest(before["artifacts"]["blend"]) == original["sha256"],
            "不能指回遷移前的工作空間")
    old = measure(rollback, scene, name)
    require(old["build_id"] == record["build_id"] and new["build_id"] == target != old["build_id"],
            (old, new))
    for item in (old, new):
        require(item["id"] == expected["id"] and item["faces"] == expected["faces"]
                and math.isclose(item["area"], expected["area"], abs_tol=1e-6), item)
    # 將原生網格結果獨立另存，方便使用者以官方 Blender 開啟。
    shutil.copyfile(after["artifacts"]["blend"], output / "road.blend")
    return {"scene_id": scene, "preflight": entry, "rejected": reject, "provenance": provenance,
            "before": old, "after": new, "rollback": report["rollback"], "revision": report["revision"],
            "history_preserved": True, "blend": str(output / "road.blend")}


def city(output, external):
    output.mkdir()
    source = clone(ROOT / "demo" / "workspace", output)
    target = cli(source, "engine", "register", "--path", external)
    key = target["build_id"]
    test = cli(source, "engine", "test", key, "--suite", "smoke")
    require(test["passed"], test)
    before = cli(source, "inspect", "--target", "city")
    require(before["engine"]["build_id"] != key, "請指定與城市來源不同的引擎。")
    plan = cli(source, "workspace", "preflight", "--engine", key)
    require(plan["compatible"] and not plan["missing"], plan)
    dest = output / "other-version"
    report = cli(source, "workspace", "migrate", "--engine", key, "--path", dest)
    after = cli(dest, "inspect", "--target", "city")
    require(after["buildings"] == before["buildings"] and after["overrides"] == before["overrides"]
            and after["engine"]["build_id"] == key, "城市覆寫、識別或引擎鎖遺失")
    require(cli(source, "inspect", "--target", "city")["world_revision"] == before["world_revision"],
            "遷移改寫了來源城市")
    return {"target_version": target["version"], "build_id": key,
            "source_build_id": before["engine"]["build_id"], "buildings": len(after["buildings"]),
            "overrides": after["overrides"], "changes": report["changes"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, default=ROOT / "demo" / "m4" / "core",
                        help="已通過的 M4 本體驗收目錄")
    parser.add_argument("--external", type=Path, default=ROOT / ".runtime/m5/blender/blender.exe")
    parser.add_argument("--road-only", action="store_true", help="只驗證 ENG-06，略過外接城市測試")
    args = parser.parse_args()
    base = ROOT / "demo" / "m5" / "migration"
    base.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="run-", dir=base))
    print(out, flush=True)
    report = {"road": road(out / "core", args.core.resolve())}
    if not args.road_only:
        report["city"] = city(out / "city", args.external.resolve(strict=True))
    write_json(out / "report.json", dict(report, passed=True))
    print("PASS", out / "report.json")


if __name__ == "__main__":
    main()
