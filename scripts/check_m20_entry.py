"""以兩份真實 M8 編譯內容及內嵌海岸驗收 M20 玩家，不開視窗或使用 GPU。"""
import argparse
from base64 import b64encode
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from struct import pack
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
WIN = os.name == "nt"
PLATFORM = "windows-x64" if WIN else "linux-x64"
PLAYER = "b3d-player.exe" if WIN else "b3d-player"


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def hashes(root):
    return {p.relative_to(root).as_posix(): digest(p) for p in root.rglob("*") if p.is_file()}


def fixture(folder, name):
    # Generate our own two-triangle panels. Only these fresh files are authorized for the test package.
    data = pack("<12f6H", -1, -1.5, 0, 1, -1.5, 0, 1, 1.5, 0, -1, 1.5, 0, 0, 1, 2, 2, 3, 0)
    node = dict(name=name, mesh=0, extras=dict(b3d_id=name),
                translation=[605, 1.8, -32] if name == "tower_door" else [-10, 2.6, -29])
    doc = dict(asset={"version": "2.0"}, scene=0, scenes=[{"nodes": [0]}], nodes=[node],
               buffers=[dict(uri="data:application/octet-stream;base64," + b64encode(data).decode(),
                             byteLength=len(data))],
               bufferViews=[dict(buffer=0, byteLength=48), dict(buffer=0, byteOffset=48, byteLength=12)],
               accessors=[dict(bufferView=0, componentType=5126, count=4, type="VEC3",
                               min=[-1, -1.5, 0], max=[1, 1.5, 0]),
                          dict(bufferView=1, componentType=5123, count=6, type="SCALAR")],
               meshes=[dict(primitives=[dict(attributes={"POSITION": 0}, indices=1)])])
    if name == "lamp":
        doc["extensionsUsed"] = ["KHR_lights_punctual"]
        doc["extensions"] = {"KHR_lights_punctual": {"lights": [dict(type="point", intensity=90)]}}
        node["extensions"] = {"KHR_lights_punctual": {"light": 0}}
    path = folder / (name + ".gltf")
    with path.open("xb") as stream:
        stream.write(json.dumps(doc).encode())
    return path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build", type=Path, required=True, help="本機 M20 玩家建置輸入目錄")
    parser.add_argument("--work", type=Path, required=True, help="新目錄")
    args = parser.parse_args()
    work, build = args.work.resolve(), args.build.resolve()
    work.mkdir()
    ws = work / "ws"
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    sources = {"lamp": fixture(work, "lamp"), "gate": fixture(work, "tower_door")}
    before = {k: digest(v) for k, v in sources.items()}
    inputs = hashes(build)

    def cli(*args, request=None):
        p = subprocess.run([sys.executable, "-B", "-s", "-m", "b3d", *args, "--json"], cwd=ROOT,
                           input=json.dumps(request).encode() if request else None,
                           capture_output=True, env=env, timeout=120)
        check(p.stdout, p.stderr)
        response = json.loads(p.stdout)
        check(p.returncode == 0 and response.get("success"), response)
        return response["result"]

    def call(op, targets, **parameters):
        req = dict(protocol="1.0", request_id=uuid4().hex, workspace=str(ws), branch="main",
                   operation="game." + op, targets=targets, parameters=parameters,
                   options={"idempotency_key": uuid4().hex})
        return cli("execute", "--stdin", request=req)

    cli("workspace", "init", "entry", "--path", str(ws))
    versions = {}
    for name, path in sources.items():
        row, = call("asset.import", [name], format="gltf", path=str(path), authorized=True)["items"]
        rev, = call("asset.compile", [name], sources=[dict(asset_id=name, revision=row["revision"])],
                    release=True)["items"]
        versions[name] = rev["manifest_digest"]
    targets = ["coast", "gate", "lamp"]
    plan = call("release.plan", targets, products=["player"], platforms=[PLATFORM],
                entry_world_id="lamp", build_dirs={PLATFORM: str(build)})["plan"]
    check(plan["can_build"], plan["missing"])
    result = call("release.build", targets, plan_id=plan["plan_id"])
    index = Path(result["index_path"])
    pkg, = json.loads(index.read_bytes())["packages"]
    archive = index.parent / pkg["filename"]
    check(digest(archive) == pkg["artifact_id"], "package digest")
    folder = work / "獨立 玩家"
    # Only unpack our freshly built archive, after the M20 packer verified each member.
    shutil.unpack_archive(archive, folder)
    current = hashes(folder)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    check(manifest["entry_world_id"] == "lamp", "wrong release entry")
    payloads = {key: folder / "worlds" / (sha256(key.encode()).hexdigest() + ".json") for key in sources}
    elsewhere = work / "unrelated"
    elsewhere.mkdir()
    (elsewhere / "manifest.json").write_bytes(b"{}")
    denied = {}

    def run(*params, location=folder, error=None):
        p = subprocess.run([str(location / PLAYER), *map(str, params), "--json"], cwd=elsewhere,
                           capture_output=True, timeout=60)
        check(p.stdout, (params, p.returncode, p.stderr))
        data = json.loads(p.stdout)
        if error:
            check(p.returncode != 0 and data["error"]["code"] == error, (params, data))
            return error
        # Short probes intentionally stop at the requested tick budget.
        limited = (params[:3] == ("--headless", "--ticks", "3") and p.returncode == 1
                   and data.get("policy", {}).get("reason") == "tick_budget" and data["tick"] in (3, 6))
        check(p.returncode == 0 or limited, (params, data))
        return data

    def play(*params, **options):
        return run("--headless", "--ticks", "3", *params, **options)

    listing = run("--list-worlds")
    check(listing["worlds"] == manifest["worlds"] and listing["entry_world_id"] == "lamp", listing)
    caps = run("--capabilities")
    check({"--world", "--list-worlds"} <= set(caps["flags"]), "missing CLI flags")
    saved, trace = work / "gate.save", work / "gate.trace"
    lamp = run("--headless")
    gate = play("--world", "gate", "--save", saved, "--trace", trace)
    saved_digest = digest(saved)
    loaded = play("--load", saved)
    replay = play("--replay", trace)
    for name, row in (("lamp", lamp), ("gate", gate), ("gate", loaded), ("gate", replay)):
        check(row["content_world_id"] == name and row["world_revision"] == versions[name]
              and row["content_sha256"] == digest(payloads[name]) and row["gameplay_world_id"] == "island", row)
    check(lamp["authored_lights"] and not gate["authored_lights"], "expected authored lights only in lamp")
    initial = json.loads(trace.read_bytes().splitlines()[0])["initial"]
    check("tower_door" in initial["door_bindings"], "missing gameplay binding")
    coast = play("--world", "coast")
    check(coast["content_world_id"] == "coast" and "content_sha256" not in coast, coast)
    builtin_save = work / "coast.save"
    play("--world", "coast", "--save", builtin_save)
    restored = play("--load", builtin_save)
    check(restored["content_world_id"] == "coast" and "authored_lights" not in restored, restored)
    explicit = play("--content", payloads["gate"])
    check(explicit["content_sha256"] == gate["content_sha256"] and explicit["content_source"] == "external",
          "external content precedence")
    standalone = work / "standalone"
    standalone.mkdir()
    shutil.copy2(folder / PLAYER, standalone / PLAYER)
    check(play(location=standalone)["content_source"] == "builtin", "standalone regression")
    check(play("--content", payloads["lamp"], location=standalone)["content_sha256"] == lamp["content_sha256"],
          "standalone explicit content")

    for label, switches, code in [
        ("unknown", ["--world", "../missing"], "NOT_FOUND"),
        ("two_selectors", ["--world", "lamp", "--content", payloads["gate"]], "INVALID_ARGUMENT"),
        ("load_and_select", ["--world", "gate", "--load", saved], "INVALID_ARGUMENT"),
        ("cross_world_save", ["--world", "lamp", "--save", saved], "REVISION_CONFLICT"),
    ]:
        denied[label] = play(*switches, error=code)

    for fault in ("entry", "identity", "revision", "missing", "absent", "bytes", "file_digest",
                  "duplicate", "platform", "legacy"):
        bad = work / ("bad-" + fault)
        bad.mkdir()
        shutil.copy2(folder / PLAYER, bad / PLAYER)
        if fault != "absent":
            shutil.copytree(folder / "worlds", bad / "worlds")
        meta = json.loads((folder / "manifest.json").read_bytes())
        filename = payloads["lamp"].relative_to(folder)
        file = next(row for row in meta["files"] if row["path"] == filename.as_posix())
        if fault == "entry":
            meta["entry_world_id"] = "absent"
        elif fault == "identity":
            replacement = payloads["gate"].read_bytes()
            (bad / filename).write_bytes(replacement)
            file.update(size=len(replacement), sha256=sha256(replacement).hexdigest())
            meta["worlds"]["lamp"]["content_sha256"] = file["sha256"]
        elif fault == "revision":
            meta["worlds"]["lamp"]["world_revision"] = versions["gate"]
        elif fault == "missing":
            meta["asset_sources"] = []
        elif fault == "bytes":
            (bad / filename).write_bytes(b"{}")
        elif fault == "file_digest":
            file["sha256"] = "a" * 64
        elif fault == "duplicate":
            meta["files"].append(file)
        elif fault == "platform":
            meta["platform"] = "linux-x64" if WIN else "windows-x64"
        elif fault == "legacy":
            for key, original in payloads.items():
                scene = json.loads(original.read_bytes())
                scene.pop("_b3d_world")
                meta["worlds"][key].pop("content_sha256")
                data = json.dumps(scene, sort_keys=True).encode()
                rel = original.relative_to(folder)
                (bad / rel).write_bytes(data)
                item = next(row for row in meta["files"] if row["path"] == rel.as_posix())
                item.update(size=len(data), sha256=sha256(data).hexdigest())
        (bad / "manifest.json").write_bytes(json.dumps(meta).encode())
        if fault == "legacy":
            previous = play(location=bad)
            check(previous["content_world_id"] == "lamp" and previous["authored_lights"], previous)
            continue
        denied[fault] = play(location=bad, error="INTEGRITY_ERROR")

    check(digest(saved) == saved_digest and hashes(folder) == current and digest(archive) == pkg["artifact_id"],
          "original package or save changed")
    check(before == {k: digest(v) for k, v in sources.items()} and inputs == hashes(build), "source changed")
    report = dict(platform=PLATFORM, package=pkg["artifact_id"], player=digest(folder / PLAYER),
                  entry="lamp", worlds=versions, content={k:digest(v) for k,v in payloads.items()},
                  lamp_lights=len(lamp["authored_lights"]), lamp_ticks=lamp["tick"],
                  gate_doors=sorted(initial["door_bindings"]),
                  loaded=loaded["content_world_id"], replay=replay["content_world_id"], embedded="coast",
                  explicit=True, standalone=True, legacy_manifest=True, unchanged=True, negative=denied)
    (work / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
