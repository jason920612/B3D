"""M20 解壓版編輯器的材質操作驗收，兩平台使用相同來源與測點。"""
import sys
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import time
import zipfile


ROOT = Path(__file__).resolve().parents[1]
WORKERS = ("game_commands_m11_bake.py", "m11_bake.py", "m11_bake_graph.py", "m11_bake_worker.py",
           "m8_blend.py", "m8_blend_worker.py", "blender_scene.py", "migration_probe.py")
FIXTURE = """
import bpy
from pathlib import Path
obj = bpy.data.objects['Cube']
for m in list(bpy.data.materials):
    bpy.data.materials.remove(m, do_unlink=True)
obj.name = 'Card'
mesh = bpy.data.meshes.new('Card')
mesh.from_pydata([(-1,-1,0), (1,-1,0), (1,1,0), (-1,1,0)], [], [(0,1,2,3)])
uv = mesh.uv_layers.new(name='UVMap')
for i, p in enumerate([(0,0), (1,0), (1,1), (0,1)]):
    uv.data[i].uv = p
obj.data = mesh
mat = bpy.data.materials.new('Surface')
mat.use_nodes = True
obj.data.materials.append(mat)
shader = mat.node_tree.nodes.get('Principled BSDF')
shader.inputs['Base Color'].default_value = (.18, .50, .75, 1)
shader.inputs['Roughness'].default_value = .35
bpy.ops.wm.save_as_mainfile(filepath=str(Path.cwd() / 'card.blend'))
"""
CLIENT = """
import json, sys
from pathlib import Path
editor = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(editor))
from game.editor.client import Client
import b3d
assert Path(b3d.__file__).resolve().is_relative_to(editor)
if sys.platform == "win32":
    assert Path(sys.executable).resolve().is_relative_to(editor)
client = Client({"workspace": sys.argv[2], "surface": "standalone", "branch": "main"})
request = json.load(sys.stdin)
print(json.dumps(client.run(**request)))
"""


def digest(file):
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check(condition, details):
    if not condition:
        raise RuntimeError(details)


@contextmanager
def extracted_editor():
    with tempfile.TemporaryDirectory(prefix="M20 烘焙 ") as tmp:
        try:
            yield tmp
        finally:
            # 宿主會在最後一次操作後保留管道約五秒，再釋放執行檔。
            host = Path(tmp)/"editor"/".runtime"/"game"/"build"/"b3d-game.exe"
            deadline = time.monotonic()+30
            while host.is_file():
                try:
                    host.unlink()
                    break
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.5)


def unpack(archive, editor, linux):
    if linux:
        with tarfile.open(archive, "r:gz") as bundle:
            check(all(m.isfile() or m.isdir() for m in bundle), "不允許連結與裝置檔")
            check(len(set(bundle.getnames())) == len(bundle.getmembers()), "重複的封裝路徑")
            manifest = json.load(bundle.extractfile("manifest.json"))
            check(manifest["platform"] == "linux-x64" and manifest["product"] == "editor", "需要 Linux 編輯器")
            bundle.extractall(editor, filter="data")
    else:
        with zipfile.ZipFile(archive) as bundle:
            manifest = json.loads(bundle.read("manifest.json"))
            check(manifest["platform"] == "windows-x64" and manifest["product"] == "editor", "需要 Windows 編輯器")
            for name in bundle.namelist():
                check((editor/name).resolve().is_relative_to(editor), "套件路徑越界")
            bundle.extractall(editor)
    for entry in manifest["files"]:
        path = (editor/entry["path"]).resolve()
        check(path.is_relative_to(editor) and digest(path) == entry["sha256"], entry["path"])
    return manifest


def run(archive, blender, overlay=False, *, linux=False):
    check(sys.platform == ("linux" if linux else "win32"), "請在對應平台執行")
    archive, blender = archive.resolve(strict=True), blender.resolve(strict=True)
    with extracted_editor() as tmp:
        home = Path(tmp).resolve()
        editor, workspace = home/"editor", home/"work"
        manifest = unpack(archive, editor, linux)
        existing = [name for name in WORKERS if (editor/"b3d"/name).is_file()]
        if overlay:
            # 僅在新解壓副本蓋上與 m20_refresh 相同的 b3d 檔案類型。
            for src in (ROOT/"b3d").rglob("*"):
                if src.suffix in (".py", ".gltf"):
                    dst = editor/src.relative_to(ROOT)
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, dst)
        missing = [name for name in WORKERS if not (editor/"b3d"/name).is_file()]
        check(not missing, {"missing": missing})
        python = Path("/usr/bin/python3") if linux else editor/"python"/"python.exe"
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "BLENDER", "B3D_"))}
        env.update(PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", B3D_WORKER_THREADS="2",
                   TEMP=tmp, TMP=tmp, BLENDER_USER_RESOURCES=tmp)
        if linux:
            env.update(PATH="/usr/bin:/bin", HOME=tmp, TMPDIR=tmp)
        else:
            env["PATH"] = str(Path(env["SYSTEMROOT"])/"System32") + os.pathsep + env["SYSTEMROOT"]

        def call(args, *, cwd=home, data=None, raw=False):
            result = subprocess.run(args, cwd=cwd, env=env, input=json.dumps(data).encode() if data else b"",
                                    capture_output=True, timeout=240, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            check(not result.returncode, (str(args[0]), result.stdout[-1800:].decode("utf8", "replace"),
                                          result.stderr[-1800:].decode("utf8", "replace")))
            if not raw:
                return json.loads(result.stdout)

        def send(op, params, targets=None, error=None):
            reply = call([python, "-I", "-B", "-c", CLIENT, editor, workspace],
                         data=dict(operation=op, targets=targets or [], parameters=params))
            if error:
                check(not reply["success"] and reply["error"]["code"] == error, reply)
                return error
            check(reply["success"], reply)
            return reply["result"]

        launcher = editor/("b3d-editor" if linux else "b3d-editor.exe")
        schema = call([launcher, "schema", "game.material.bake", "--panel", "material", "--json"])
        check(len(schema["items"]) == 1 and schema["items"][0]["permission"] == "write", schema)
        call([python, "-B", "-m", "b3d", "workspace", "init", "studio", "--path", workspace, "--json"], cwd=editor)
        call([blender, "--background", "--factory-startup", "--disable-autoexec", "--threads", "2",
              "--python-exit-code", "1", "--python-expr", FIXTURE], cwd=workspace, raw=True)
        path = workspace/"card.blend"
        original = digest(path)
        source = dict(scene="Scene", entity_id="object:Card", material_id="card", channels=["base_color", "roughness"],
                      slot=0, frame=1, uv="UVMap")
        args = dict(width=8, height=8, profiles=["G1"], allow_bake=True,
                    sources=[dict(source, path=path.name, source_digest=original)])
        missing_blender = send("game.material.bake", dict(args, blender=str(home/"unavailable.exe")),
                               error="MISSING_DEPENDENCY")
        raw = send("game.material.bake", dict(args, blender=str(blender)))
        imported = send("game.asset.import", dict(format="blend", path=path.name, blender=str(blender)), ["coast"])
        revision = imported["items"][0]["revision"]
        pinned = send("game.material.bake", dict(args, blender=str(blender),
                      sources=[dict(source, asset_id="coast", revision=revision)]))
        check(pinned["bakes"][0]["revision"] == revision, pinned)
        check(raw["materials"][0]["preview"] == pinned["materials"][0]["preview"], "兩種來源取樣不同")
        instance = send("game.runtime.create", dict(fixture="counter"), ["coast"])["items"][0]
        shot = send("game.render.capture", dict(width=8, height=8, shading="lit", planes=["scene_linear"],
                    views=[dict(world_id="coast", camera_id="ray8", tick=0, instance_id=instance["instance_id"])],
                    lighting={"candidate": pinned["candidate"], "bindings": {"ray/plane": "card"}, "lights": []}), ["coast"])
        sample = send("game.render.inspect", dict(task_id=shot["task_id"], pixel=[4, 4]))["layers"][0]
        check(sample["material"] == "card" and abs(sample["roughness"]-.35) < .0001 and
              all(abs(a-b)<.0001 for a, b in zip(sample["base_color"], [.18, .5, .75], strict=True)), sample)
        check(original == digest(path), "來源遭到修改")
        return dict(archive_sha256=digest(archive), build_id=manifest["build_id"], overlay=overlay,
                    platform=manifest["platform"], python="system" if linux else "bundled",
                    blender_binary_sha256=digest(blender),
                    missing_before_overlay=sorted(set(WORKERS)-set(existing)), schema_digest=schema["digest"],
                    files={n: digest(editor/"b3d"/n) for n in WORKERS}, blender=raw["bakes"][0]["version"],
                    missing_blender=missing_blender, source_sha256=original, m8_revision=revision, source_unchanged=True,
                    direct_candidate=raw["candidate"], pinned_candidate=pinned["candidate"], inspected=sample)



