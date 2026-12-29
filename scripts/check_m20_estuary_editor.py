"""從原封編輯器驗收多世界編譯，並比較兩平台可攜清單。"""
import argparse
import base64
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parent))
import m19_authoring as kit
from check_m12_interpolation import build as terrain
from m20_editor_worlds import scratch


WORLDS = [f"coast-{i*37 % 97:03}" for i in range(97)]
DENIED, MISSING = WORLDS[13], WORLDS[75]
ERRORS = {DENIED: "PERMISSION_DENIED", MISSING: "MISSING_DEPENDENCY"}
PLATFORM = "windows-x64" if os.name == "nt" else "linux-x64"


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def triangle(number):
    data = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, number + 1, 0)
    uri = "data:application/octet-stream;base64," + base64.b64encode(data).decode()
    return canonical(dict(asset={"version": "2.0"}, scene=0, scenes=[dict(nodes=[0])],
                          nodes=[dict(name="sail", mesh=0)], buffers=[dict(uri=uri, byteLength=len(data))],
                          bufferViews=[dict(buffer=0, byteLength=len(data))],
                          accessors=[dict(bufferView=0, componentType=5126, type="VEC3", count=3)],
                          meshes=[dict(primitives=[dict(attributes={"POSITION": 0})])]))


class Editor:
    def __init__(self, folder, workspace):
        self.folder = folder
        self.workspace = workspace
        self.python = folder / "python/python.exe" if os.name == "nt" else Path(sys.executable)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("B3D_", "PYTHON"))}
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        source = self.python_call("-c", "import b3d;print(b3d.__file__)").decode().strip()
        require(Path(source).resolve() == folder / "b3d/__init__.py", "CLI import escaped editor")
        self.cli("workspace", "init", "estuary", "--path", workspace)
        params = self.cli("schema", "game", "asset", "compile")["parameters"]
        require({"required": ["sources_by_world"]} in params["oneOf"] and
                params["properties"]["workers"]["maximum"] == 64, "batch schema")

    def python_call(self, *args, data=None):
        run = subprocess.run([self.python, "-B", "-E", "-s", "-X", "utf8", *args], cwd=self.folder,
                             env=self.env, input=data, capture_output=True, timeout=120)
        require(run.returncode == 0, (run.stdout or run.stderr)[-1500:])
        return run.stdout

    def cli(self, *args, packet=None):
        response = json.loads(self.python_call("-m", "b3d", *args, "--json",
                                               data=canonical(packet) if packet else None))
        require(response["success"], response.get("error"))
        return response["result"]

    def asset(self, op, targets, key=None, **params):
        options = {"idempotency_key": key} if key else {}
        if op == "compile":
            options["async"] = True
        packet = dict(protocol="1.0", operation="game.asset." + op, workspace=str(self.workspace),
                      branch="main", request_id=uuid4().hex, targets=targets, parameters=params, options=options)
        return self.cli("execute", "--stdin", packet=packet)

    def batch(self, key, sources, expected):
        def submit():
            return self.asset("compile", WORLDS, key, sources_by_world=sources, portable=True,
                              release=True, workers=2)
        task = submit()["task_id"]
        deadline = time.monotonic() + 300
        items, pages, cursor = [], [], []
        while True:
            require(time.monotonic() < deadline, "task timeout")
            page = self.cli("task", "get", task, "--workspace", self.workspace, "--limit", "13", *cursor)
            if page["status"] in ("queued", "running"):
                time.sleep(.15)
                continue
            require(page["status"] == ("partial" if expected else "succeeded"), page.get("error"))
            require(page["result"]["metrics"] == dict(workers=2, succeeded=len(WORLDS)-len(expected),
                                                       failed=len(expected)), "wrong task totals")
            items.extend(page["items"])
            pages.append(len(page["items"]))
            if not page["next_cursor"]:
                break
            require(len(items) < len(WORLDS), "bad cursor")
            cursor = ["--cursor", page["next_cursor"]]
        require(pages == [13]*7+[6] and [r["target"] for r in items] == WORLDS, "wrong page order")
        require({r["target"]: r["error"]["code"] for r in items if "error" in r} == expected, "world errors")
        require(submit()["task_id"] == task, "repeated batch created a new task")
        return items, pages


def exercise(editor):
    folder = editor.workspace
    assets = folder / ".b3d/game" / kit.digest(b"main") / "assets"
    inputs, refs = {}, {}
    for i, world in enumerate([*WORLDS, "restricted"]):
        key = "sail-" + world
        path = folder / (key + ".gltf")
        path.write_bytes(triangle(i))
        inputs[path] = kit.digest(path.read_bytes())
        row, = editor.asset("import", [key], "import-" + key, format="gltf", path=path.name,
                            portable=True, authorized=world != "restricted")["items"]
        refs[world] = dict(asset_id=key, revision=row["revision"])
    require(len(set(inputs.values())) == len(inputs), "duplicate fixtures")

    def verify(row, ref):
        world, digest = row["target"], row["manifest_digest"]
        manifest = json.loads(kit.pinned(assets / "manifests" / digest, digest))
        portable, = row["portable_sources"]
        require(row["published"] and manifest["world_id"] == world and manifest["release"] and
                manifest["source_identity"] == "b3d.portable/1" and manifest["sources"] == [portable] and
                portable["asset_id"] == ref["asset_id"] and portable.get("transform") == ref.get("transform"),
                "unexpected portable source")
        for block in row["blocks"]:
            kit.pinned(assets / "blocks" / block["digest"], block["digest"])
        return digest

    def heads():
        return {w: (assets / "worlds" / kit.digest(w.encode())).read_text("ascii") for w in WORLDS}

    first = {w: [refs[w]] for w in reversed(WORLDS)}
    rows, pages = editor.batch("publish", first, {})
    old = {row["target"]: verify(row, first[row["target"]][0]) for row in rows}
    require(old == heads() and len(set(old.values())) == 97, "published world mismatch")
    moved = {w: [dict(refs[w], transform=[1, 0, 0, 4, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1])]
             for w in reversed(WORLDS)}
    moved[DENIED] = [refs["restricted"]]
    moved[MISSING] = [dict(refs[MISSING], revision="0"*64)]
    changed, partial_pages = editor.batch("relocate", moved, ERRORS)
    current = old.copy()
    for row in changed:
        w = row["target"]
        if w not in ERRORS:
            current[w] = verify(row, moved[w][0])
            require(current[w] != old[w], "unchanged transform")
    require(current == heads(), "wrong world advanced on a failed compile")
    for row in rows:
        w = row["target"]
        verify(row, refs[w])
        item, = editor.asset("verify", [w], manifest_digest=current[w])["items"]
        require(item["verified"] and item["target"] == w and item["manifest_digest"] == current[w],
                "native verification")
    for path, pin in inputs.items():
        kit.pinned(path, pin)
    return dict(workers=2, published=old, pages=pages, updated=current, partial_pages=partial_pages,
                partial_succeeded=sum(old[w] != current[w] for w in WORLDS),
                failed_heads_preserved=sorted(w for w in WORLDS if old[w] == current[w]),
                errors=ERRORS, old_manifests_verified=len(rows), native_verified=len(current),
                idempotent=True, original_files_unchanged=len(inputs))


def run(index, pin):
    release = json.loads(kit.pinned(index, pin))
    files, modes, artifact = kit.read_editor(index, release, PLATFORM)
    with scratch("estuary-") as tmp:
        root = Path(tmp).resolve()
        folder = root / "editor"
        for name, data in files.items():
            dest = folder / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as stream:
                stream.write(data)
            if os.name != "nt":
                dest.chmod(modes[name])
        report = exercise(Editor(folder, root / "workspace"))
        host = folder / ".runtime/game/build/b3d-game.exe"
        report["terrain"] = {op: terrain(host, root / op, op)
                             for op in ("island.terrain@1.0.0", "island.lowlands@1.0.0")}
        require(report["terrain"]["island.terrain@1.0.0"]["height_m"] == 4.824027000592792,
                "pine interpolation")
        for name, data in files.items():
            require((folder/name).read_bytes() == data, "editor file changed")
    return dict(platform=PLATFORM, release_id=release["release_id"], index_sha256=pin,
                editor_sha256=artifact, python="embedded" if os.name == "nt" else "system",
                result=report)


def compare(index, pin, reports):
    release = json.loads(kit.pinned(index, pin))
    rows = [json.loads(path.read_bytes()) for path in reports]
    editors = {item["platform"]: item["artifact_id"] for item in release["packages"] if item["product"] == "editor"}
    require({r["platform"] for r in rows} == set(kit.PLATFORMS), "wrong platform pair")
    for row in rows:
        require(row["index_sha256"] == pin and row["release_id"] == release["release_id"] and
                row["editor_sha256"] == editors[row["platform"]], "wrong release")
    a, b = [row["result"] for row in rows]
    require(a == b and list(a["published"]) == list(a["updated"]) == WORLDS, "world results diverged")
    require(a["errors"] == ERRORS and a["failed_heads_preserved"] == sorted(ERRORS) and
            a["partial_succeeded"] == 95 and a["pages"] == a["partial_pages"] == [13]*7+[6] and
            a["native_verified"] == a["old_manifests_verified"] == len(WORLDS), "incomplete evidence")
    result = {key: value for key, value in a.items() if key not in ("published", "updated")}
    for key in ("published", "updated"):
        result[key] = dict(count=len(a[key]), sha256=kit.digest(canonical(a[key])))
    return dict(release_id=release["release_id"], index_sha256=pin, editors=editors,
                platforms={r["platform"]: r["python"] for r in rows}, **result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compare", nargs=2, type=Path)
    args = parser.parse_args()
    require(not os.path.lexists(args.output), "choose a new report")
    index = args.index.resolve(strict=True)
    report = compare(index, args.sha256, args.compare) if args.compare else run(index, args.sha256)
    with args.output.open("x", encoding="utf8", newline="\n") as stream:
        print(json.dumps(report, indent=2), file=stream)
    print(report["release_id"], args.output)
