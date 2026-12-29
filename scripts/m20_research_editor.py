"""在完成 M19 驗證的 Windows 工作空間建立隔離的 M20 宿主研究包。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import game, m19player, m19state, m20, m20_archive
from b3d.m20_research import HOST
from scripts.m20_candidate import call


def check(ok, message):
    if not ok:
        raise ValueError(message)


def editor(index_path, expected):
    index = json.loads(index_path.read_bytes())
    check(index.pop("release_id") == expected == m20.digest(index), "發行索引不符")
    row, = [p for p in index["packages"] if p["product"] == "editor" and p["platform"] == "windows-x64"]
    check(row["filename"] == "b3d-editor-windows-x64.zip", "編輯器包名不符")
    path = index_path.parent / row["filename"]
    manifest = m20_archive.verify(path, row)
    return path, {r["path"]: r["sha256"] for r in manifest["files"]}, row["artifact_id"]


def payload(files):
    return {k:v for k,v in files.items() if k not in ("NOTICE.md", "QUICKSTART.txt")
            and not k.startswith("notices/")}


def stage(path, files, dest):
    with ZipFile(path) as source:
        for name, expected in payload(files).items():
            target = (dest if name == "b3d-install.exe" else dest/"editor-dist") / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with source.open(name) as src, target.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            check(m20.file_digest(target) == expected, name)


def exercise(path, sha, out):
    # 僅在新目錄載入核准的宿主，其他編輯器檔案不加入程序搜尋路徑。
    folder = out/"probe"
    folder.mkdir()
    host = folder/"b3d-game.exe"
    with ZipFile(path) as package, host.open("xb") as dst:
        dst.write(package.read(HOST))
    check(m20.file_digest(host) == sha, "解壓後的程式摘要不符")
    routes = []
    for world in ("harbor", "orchard"):
        case = dict(executable=str(host), suite_id="lighthouse_layout_v1", policy_id="driver_rules_v1",
                    world_id=world, seed=7, budget={"max_wall_seconds": 150})
        result = m19player.play(None, None, case)
        check(result["verdict"] == "pass" and result["last"]["returned"], "燈塔路線未通過")
        (out/(world+".json")).write_bytes(m19state.encoded(result))
        routes.append(dict(world=world, seed=7, ticks=result["ticks"], raw_digest=m19state.digest(result)))
    req = dict(protocol="1.0", request_id=uuid4().hex, operation="game.render.trace", workspace="trial",
               branch="main", targets=["harbor"], parameters={})
    with TemporaryDirectory() as tmp:
        code, reply = game._invoke(["--root", tmp], m19state.encoded(req)+b"\n", timeout=30, binary=host)
    (out/"unsupported.json").write_bytes(m19state.encoded(dict(request=req, response=reply)))
    error = reply.get("error", {})
    check(code and reply["request_id"] == req["request_id"] and not reply["success"]
          and error.get("message") == "Unknown operation" and error["details"]["operation"] == req["operation"],
          "無法確認研究宿主拒絕未編入的圖形操作")
    return dict(routes=routes, rejected_operation=req["operation"], error=error["code"])


def run(args):
    ws, out = args.workspace.resolve(), args.output.resolve()
    d = m19state.directory(ws, {})
    record = m19state.load(d, args.validation_id)
    build = m19state.load(d, record["build_id"])
    check(record["scope"] == "headless_memory" and build["sha256"] == args.host_sha256
          and os.environ.get("B3D_RESEARCH_TRUSTED_DIGEST") == build["source_digest"],
          "請核准研究候選的來源與宿主摘要")
    before = {p.name: m20.file_digest(p) for p in d.glob("*.json")}
    base, original, _ = editor(args.index, args.release_id)
    out.mkdir(parents=True)
    inputs = out/"inputs"
    stage(base, original, inputs)
    params = dict(products=["editor"], platforms=["windows-x64"], validation_id=args.validation_id,
                  build_dirs={"windows-x64": str(inputs)}, notes="Local headless host research only")
    control = call(ws, "plan", params)["plan"]
    binding, = control["validation"]["bindings"]
    check(binding["status"] == "unbound" and binding["reason"] == "different_host"
          and binding["host_sha256"] == original[HOST], "對照宿主被錯誤綁定")
    exe = Path(build["executable"])
    shutil.copyfile(exe, inputs/"editor-dist"/HOST)
    for name in ("CMakeCache.txt", "b3d-modules.txt"):
        shutil.copyfile(exe.parent/name, inputs/name)
    check((inputs/"b3d-modules.txt").read_text().splitlines() == build["modules"], "模組不符")
    plan = call(ws, "plan", params)["plan"]
    check(plan["can_build"] and plan["validation"]["bindings"][0]["status"] == "editor_host_sha256_match",
          "研究宿主無法綁定")
    built = call(ws, "build", {"plan_id": plan["plan_id"]})
    ref = {"release_id": built["release_id"]}
    audit = call(ws, "verify", ref)["report"]
    state = call(ws, "inspect", ref)
    index = state["index"]
    proof = index["validation"]
    check(proof == plan["validation"] and audit["preview"] and not audit["stable"]
          and not proof["release_qualified"] and not index["external_distribution"]
          and not state["channels"], "僅允許未啟用的本機研究包")
    path, files, artifact = editor(Path(built["index_path"]), built["release_id"])
    check(payload(files) == dict(payload(original), **{HOST: args.host_sha256}), "研究包另有未預期的產品差異")
    result = exercise(path, args.host_sha256, out)
    check(before == {p.name: m20.file_digest(p) for p in d.glob("*.json")}, "M19 紀錄已變更")
    report = dict(**ref, source_release_id=args.release_id, artifact_id=artifact, validation=proof,
                  control=binding, audit=audit, channels=state["channels"], trial_files_unchanged=len(before),
                  external_distribution=False, **result)
    (out/"report.json").write_bytes(m20.encode(report))
    print(json.dumps(dict(**ref, artifact_id=artifact, **result)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("workspace", "index", "output"):
        parser.add_argument("--"+name, required=True, type=Path)
    for name in ("release-id", "validation-id", "host-sha256"):
        parser.add_argument("--"+name, required=True)
    run(parser.parse_args())
