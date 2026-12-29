"""A13：共享外牆材質、跨目錄搬移、缺件防護。需先執行 scripts/demo.py。"""

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
ASSET = "waterside"
FIXED = "coast/west/homes/lot-01"
LOCAL = "city/west/homes/lot-02"
FOLLOW = "city/west/homes/lot-03"
FIRST, OVERRIDE, SECOND = "#21817d", "#9f419c", "#e4be3a"


def check(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def cli(workspace, op, *targets, error=None, **params):
    request = {"protocol": "1.0", "operation": op, "request_id": uuid4().hex,
               "workspace": str(workspace), "parameters": params}
    if targets:
        request["targets"] = list(targets)
    command = [sys.executable, "-m", "b3d", "execute", "--stdin", "--json"]
    run = subprocess.run(command, cwd=ROOT, capture_output=True, encoding="utf-8",
                         input=json.dumps(request, default=str), timeout=300,
                         env={**os.environ, "PYTHONUTF8": "1"})
    try:
        response = json.loads(run.stdout)
    except ValueError as exc:
        raise RuntimeError(f"{op} 沒有回傳 JSON，{run.stdout} {run.stderr}") from exc
    check(response["request_id"] == request["request_id"], response)
    if error:
        check(run.returncode and not response["success"] and response["error"]["code"] == error,
              (op, response))
        return response["error"]
    check(run.returncode == 0 and response["success"], (op, response))
    return response["result"]


def inspect_blends(out):
    """在獨立 Blender 程序讀回資料，不依賴 B3D 的資料庫或素材載入程式。"""
    import bpy

    cases = json.loads((out / "checks.json").read_text(encoding="utf-8"))
    verified = []
    for case in cases:
        bpy.ops.wm.open_mainfile(filepath=case["blend"], load_ui=False, use_scripts=False)
        by_id = {o.get("b3d_id"): o for o in bpy.context.scene.objects}
        for target, (version, color) in case["expected"].items():
            obj = by_id[target]
            check(obj["b3d_asset_id"] == ASSET and obj["b3d_asset_version"] == version, target)
            check(obj["b3d_asset_color"].lower() == color.lower(), target)
            check(any(p.material_index == 0 for p in obj.data.polygons), target)
            mat = obj.material_slots[0].material
            rgb = mat.diffuse_color[:3]
            if mat.use_nodes:
                shader = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
                rgb = shader.inputs["Base Color"].default_value[:3]
            actual = "#" + "".join(f"{round(255 * (12.92 * c if c <= 0.0031308 else 1.055 * c ** (1/2.4) - 0.055)):02x}"
                                    for c in rgb)
            check(actual == color.lower(), (target, actual, color))
            verified.append({"stage": case["stage"], "target": target, "version": version,
                             "color": actual, "material": mat.name})
    (out / "native.json").write_text(json.dumps({"blender": bpy.app.version_string, "checks": verified},
                                              indent=2), encoding="utf-8")


def check_native(out, cases, engine):
    (out / "checks.json").write_text(json.dumps(cases, indent=2), encoding="utf-8")
    command = [engine, "--background", "--factory-startup", "--disable-autoexec",
               "--python-exit-code", "1", "--python", str(Path(__file__).resolve()), "--", str(out)]
    result = subprocess.run(command, capture_output=True, timeout=180,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        sys.stderr.buffer.write(result.stdout + result.stderr)
        raise RuntimeError("原生材質驗證失敗")
    return json.loads((out / "native.json").read_text(encoding="utf-8"))


def run_demo(source, out):
    work, restored, damaged = out / "edit", out / "restored", out / "damaged"
    archive, incomplete = out / "archive", out / "incomplete"
    source_db = source / ".b3d" / "workspace.sqlite3"
    original = digest(source_db)
    print(f"匯出原始工作空間，所有修改限定在 {out}", flush=True)
    cli(source, "workspace.export", path=out / "baseline")
    cli(work, "workspace.import", path=out / "baseline")
    engine = cli(work, "engine.list")
    check(engine["available"], engine)
    cases = []

    def record(stage, result, expected):
        path = Path(result["artifacts"]["blend"])
        check(path.is_file() and path.resolve().is_relative_to(out), path)
        cases.append({"stage": stage, "blend": str(path), "expected": expected, "sha256": digest(path)})

    def refs(directory):
        bindings = cli(directory, "asset.inspect", ASSET)["bindings"]
        return {b["target"]: (b["version"], b["mode"], b["color"].lower()) for b in bindings}

    def change(op, **params):
        print(f"asset.{op} {params}", flush=True)
        return cli(work, "asset." + op, ASSET, **params)

    v1 = change("create", color=FIRST)["version"]
    fixed = change("link", object_id=FIXED, mode="fixed", version=v1)
    record("fixed", fixed, {FIXED: (v1, FIRST)})
    fixed_before = digest(fixed["artifacts"]["blend"])
    link = change("link", object_id=LOCAL, mode="fixed", version=v1)
    record("shared", link, {LOCAL: (v1, FIRST)})
    local = change("override", object_id=LOCAL, color=OVERRIDE)
    record("local", local, {LOCAL: (v1, OVERRIDE)})
    tracking = change("link", object_id=FOLLOW, mode="tracking")
    record("tracking", tracking, {LOCAL: (v1, OVERRIDE), FOLLOW: (v1, FIRST)})
    first_refs = {FIXED: (v1, "fixed", FIRST), LOCAL: (v1, "fixed", OVERRIDE),
                  FOLLOW: (v1, "tracking", FIRST)}
    check(refs(work) == first_refs, refs(work))

    v2 = change("update", color=SECOND)["version"]
    check(v1 != v2 and refs(work) == first_refs, "追蹤引用應於同步時更新")
    synced = change("sync", object_id=FOLLOW)
    expected = {LOCAL: (v1, OVERRIDE), FOLLOW: (v2, SECOND)}
    record("sync", synced, expected)
    after_refs = {**first_refs, FOLLOW: (v2, "tracking", SECOND)}
    check(refs(work) == after_refs, refs(work))
    coast = cli(work, "inspect", "coast")
    check(coast["world_revision"] == fixed["world_revision"], "固定世界意外更新")
    check(digest(coast["artifacts"]["blend"]) == fixed_before, "固定產物變動")

    print("驗證跨目錄重開及固定引用", flush=True)
    snapshot = cli(work, "workspace.export", path=archive)
    complete = cli(restored, "workspace.import", path=archive)
    check(not complete["missing"] and complete["revision"] == snapshot["revision"], complete)
    check(refs(restored) == after_refs, refs(restored))
    city = cli(restored, "inspect", "city")
    other = cli(restored, "inspect", "coast")
    for world, prior in [(city, synced), (other, fixed)]:
        path = Path(world["artifacts"]["blend"])
        check(world["world_revision"] == prior["world_revision"], "搬移後版本改變")
        check(path.resolve().is_relative_to(restored), path)
        check(digest(path) == digest(prior["artifacts"]["blend"]), "搬移後原生檔變動")
    record("restored", city, expected)
    record("restored", other, {FIXED: (v1, FIRST)})
    shot = cli(restored, "view.capture", city["scene_id"], angle="perspective")
    check(Path(shot["path"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), shot)
    shutil.copyfile(shot["path"], out / "preview.png")
    shutil.copyfile(city["artifacts"]["blend"], out / "city.blend")
    shutil.copyfile(other["artifacts"]["blend"], out / "coast.blend")

    # 同一個世界重新建置時不得遺失資產覆寫，也不應改動另一世界。
    print("驗證移轉後重新生成的綁定", flush=True)
    plan = cli(restored, "world.plan", "city", set={"sun_angle": 48})
    check(not plan["conflicts"], plan)
    cli(restored, "world.build", "city", plan_id=plan["plan_id"])
    rebuilt = cli(restored, "inspect", "city")
    check(rebuilt["parameters"]["sun_angle"] == 48 and rebuilt["world_revision"] != city["world_revision"],
          "移轉後建置沒有更新")
    check(refs(restored) == after_refs, "移轉後建置改變綁定")
    check(cli(restored, "inspect", "coast")["world_revision"] == other["world_revision"],
          "移轉後建置改變無關世界")
    record("rebuilt", rebuilt, expected)

    # 建立缺件副本，不刪除完整匯出中的任何資料。
    missing = next(item for item in snapshot["assets"] if item["asset_id"] == ASSET and item["version"] == v2)
    omitted = archive / missing["path"]
    check(omitted.is_file() and omitted.resolve().is_relative_to(archive), omitted)
    shutil.copytree(archive, incomplete, ignore=lambda folder, names: [omitted.name]
                    if Path(folder) == omitted.parent else [])
    check(not (incomplete / missing["path"]).exists(), "缺件副本含有待排除的素材")
    broken = cli(damaged, "workspace.import", path=incomplete)
    check(broken["missing"] and broken["affected_worlds"] == ["city"], broken)
    blocked = cli(damaged, "world.plan", "city", error="MISSING_DEPENDENCY")
    unaffected = cli(damaged, "world.plan", "coast")
    check(not unaffected["conflicts"], unaffected)
    check(cli(damaged, "world.list")["revision"] == snapshot["revision"], "缺件導致版本推進")

    print("重開原生檔核對外牆材質與版本", flush=True)
    native = check_native(out, cases, engine["path"])
    check(all(digest(case["blend"]) == case["sha256"] for case in cases), "原生歷史版本被覆寫")
    check(digest(source_db) == original, "來源工作空間遭到寫入")
    report = {"case": "A13", "source": str(source), "source_db_sha256": original,
              "archive_revision": snapshot["revision"], "restored_revision": complete["revision"],
              "city_before": city["world_revision"], "city_rebuilt": rebuilt["world_revision"],
              "references": cli(work, "asset.inspect", ASSET)["bindings"],
              "native": native, "capture": shot, "affected_worlds": broken["affected_worlds"],
              "missing": broken["missing"], "blocked": blocked, "unaffected": unaffected["world_id"]}
    (out / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"驗收通過，報告儲存於 {out / 'report.json'}", flush=True)


if __name__ == "__main__":
    if "--" in sys.argv and "--python" in sys.argv:
        inspect_blends(Path(sys.argv[sys.argv.index("--") + 1]))
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--source", type=Path, default=ROOT / "demo" / "workspace")
        parser.add_argument("--output", type=Path, default=ROOT / "demo" / "m2" / "assets")
        args = parser.parse_args()
        dest = args.output.resolve()
        try:
            dest.mkdir(parents=True)
        except FileExistsError:
            dest = Path(tempfile.mkdtemp(prefix="run-", dir=dest))
        run_demo(args.source.resolve(), dest)
