"""三個入口使用相同的快照、音訊來源與已收斂的參考影像。"""
import hashlib
import os
import subprocess
import wave
from pathlib import Path
from tempfile import TemporaryDirectory


_CARD = """
import bpy
from pathlib import Path
for startup in list(bpy.data.materials):
    bpy.data.materials.remove(startup, do_unlink=True)
card = bpy.data.objects["Cube"]
mesh = bpy.data.meshes.new("Card")
mesh.from_pydata([(-1,-1,0),(1,-1,0),(1,1,0),(-1,1,0)], [], [(0,1,2,3)])
uv = mesh.uv_layers.new(name="UVMap")
for i, p in enumerate([(0,0),(1,0),(1,1),(0,1)]):
    uv.data[i].uv = p
card.data = mesh
mat = bpy.data.materials.new("Rail")
mat.use_nodes = True
mesh.materials.append(mat)
mat.node_tree.nodes.get("Principled BSDF").inputs["Roughness"].default_value = .35
bpy.ops.wm.save_as_mainfile(filepath=str(Path.cwd() / "card.blend"))
"""


def _bake(ctx):
    source = ctx.path / "card.blend"
    if source.exists():
        raise FileExistsError(source)
    with TemporaryDirectory(prefix="m18-card-") as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "BLENDER_"))}
        for key in ("BLENDER_USER_RESOURCES", "TEMP", "TMP", "TMPDIR", "USERPROFILE", "APPDATA",
                    "LOCALAPPDATA", "HOME"):
            env[key] = tmp
        subprocess.run([str(ctx.blender), "--background", "--factory-startup", "--disable-autoexec",
                        "--threads", "2", "--python-exit-code", "1", "--python-expr", _CARD],
                       cwd=ctx.path, env=env, timeout=90, check=True)
    selection = dict(path=source.name, source_digest=hashlib.sha256(source.read_bytes()).hexdigest(),
                     scene="Scene", entity_id="object:Cube", slot=0, uv="UVMap", frame=1,
                     channels=["roughness"], material_id="rail")
    ctx.add("game.material.bake", [], dict(sources=[selection], width=8, height=8, profiles=["G1"],
                                           allow_bake=True, blender=str(ctx.blender)))


def build(ctx):
    from b3d import game
    world = [ctx.world]
    session = ctx.seed("game.play.start", world, {"mode": "headless", "seed": 42})["items"][0]
    player = [session["instance_id"]]
    # 預算內建來源的計畫識別；各副本仍須自己產生計畫才能套用。
    changes = {"changes": {"buses": {"effects": {"gain_db": -3}}}}
    with TemporaryDirectory(prefix="m18-audio-") as tmp:
        plan = game._send(Path(tmp), dict(protocol="1.0", request_id="audio-preview",
                          operation="game.audio.plan", targets=world, parameters=changes))
    ctx.add("game.audio.plan", world, changes)
    ctx.add("game.audio.apply", world, {"plan_id": plan["items"][0]["plan_id"]},
            read=("game.audio.read", world, {}))
    ctx.add("game.audio.read", world, {})
    for op in ("game.audio.preview", "game.audio.render"):
        ctx.add(op, world, ctx.spec(op)["params"])
    ctx.add("game.audio.mix", player, {"gain_db": -6, "voice_budget": 8},
            read=("game.audio.inspect", player, {}))
    ctx.add("game.audio.inspect", player, {})

    for op in ("game.material.compile", "game.lighting.validate", "game.shader.build"):
        ctx.add(op, [], ctx.spec(op)["params"], panel="*")
    extra = os.environ.get("B3D_M18_EXTRA") == "1"
    if extra:
        _bake(ctx)
    else:
        ctx.skip("game.material.bake", "B3D_M18_EXTRA=1 才啟動背景 Blender 建立隔離的烘焙來源")
        ctx.skip("game.render.window", "B3D_M18_EXTRA=1 才開啟背景原生視窗")
    for op in ("game.render.probe", "game.render.trace", "game.render.pages"):
        ctx.add(op, [], ctx.spec(op)["params"], panel="*")

    runtime = ctx.seed("game.runtime.create", world, {"fixture": "counter", "seed": 7})
    view = dict(world_id=ctx.world, instance_id=runtime["items"][0]["instance_id"],
                tick=0, camera_id="main")
    frame = dict(views=[view], width=16, height=12)
    capture = dict(frame, planes=["color", "depth_m", "instance_id"])
    task = ctx.seed("game.render.capture", world, capture)
    ctx.add("game.render.inspect", [], {"task_id": task["task_id"]}, panel="*")
    ctx.add("game.render.capture", world, capture, panel="*")
    if extra:
        ctx.add("game.render.window", world,
                dict(action="open", view=view, width=256, height=192,
                     background=True, lease_ms=30000, readback=True), panel="*",
                read=("game.render.window", [], dict(action="close", window_id="$result.window_id")))
    ctx.add("game.render.stream", world, dict(frame, seed=7), panel="*")
    ctx.add("game.render.reference", world, dict(frame, seed=7, spp=4), panel="*")

    # 與 M16 一致的均勻受光牆面。只傳內容定址的檔名，確保讀取各副本自己的影像。
    scene = dict(camera=dict(position=[0, 0, 2], target=[0, 0, 0], up=[0, 1, 0], fov_y_deg=45),
                 triangles=[dict(a=[-10, -10, 0], b=[10, -10, 0], c=[0, 10, 0],
                                 entity_id="wall", primitive_id=0, material={"base_color": [.5] * 3})],
                 lights=[dict(kind="directional", direction=[0, 0, -1], intensity=100, color=[1] * 3)])

    def image(op, **options):
        row = ctx.seed(op, [], dict(scene=scene, width=2, height=2, seed=7, **options))
        return Path(row["items"][0]["frames"][0]["artifact"]).name

    pair = dict(candidate_artifact=image("game.render.stream", temporal={"gi": False, "jitter": False}),
                reference_artifact=image("game.render.reference", spp=1024, max_depth=2, convergence=True),
                relative_limit=.001)
    ctx.add("game.render.compare", [], pair, panel="*", read=("game.render.compare", [], pair))


def _image(path):
    file = Path(path)
    assert hashlib.sha256(file.read_bytes()).hexdigest() == file.stem
    return file.name


def _pcm(path, item):
    with wave.open(str(path), "rb") as audio:
        assert (audio.getnchannels(), audio.getframerate(), audio.getnframes()) == (2, 48000, item["frames"])
        digest = hashlib.sha256(audio.readframes(item["frames"])).hexdigest()
        assert digest == item["pcm_digest"]
        return digest


def _stable(data, view=None):
    if isinstance(data, list):
        return [_stable(v, view) for v in data]
    if not isinstance(data, dict):
        if view and isinstance(data, str):
            return data.replace(view, "$view")
        return data
    view = data.get("view_id", view)
    result = {}
    for key, value in data.items():
        if key in ("artifact", "difference_artifact"):
            result[key] = _image(value)
        elif key == "path" and "pcm_digest" in data:
            result[key] = _pcm(value, data)
        elif key == "frame_handle":
            # owner 是原生宿主內部遞增的裝置識別，仍保留世代、槽位與提交序號。
            assert value["owner"] > 0
            result[key] = dict(value, owner="$device")
        elif key in ("memory_usage_bytes", "memory_budget_bytes") and "adapter_id" in data:
            # 驅動程式每次查詢的可用預算隨桌面與其他程序浮動。
            continue
        elif not key.endswith("_ms"):
            result[key] = _stable(value, view)
    return result


def compare(case, result, reading):
    op = case["operation"]
    if op in ("game.material.compile", "game.material.bake"):
        material, = result["materials"]
        assert material["id"] == "rail" and abs(material["preview"]["roughness"] - .35) < .0001
        if op == "game.material.bake":
            bake, = result["bakes"]
            assert bake["source_digest"] == case["parameters"]["sources"][0]["source_digest"]
            assert bake["texture_digests"]["roughness"] and bake["fixed_frame"]
    if op == "game.shader.build":
        assert set(result["manifest"]["outputs"]) >= {"ps.dxil", "ps.spv", "vs.dxil", "vs.spv"}
    if op == "game.lighting.validate":
        assert set(result["measurements"]) >= {"A01", "A02", "A03", "A04"}
    if op == "game.render.trace":
        hit, = result["rays"]
        assert hit["blocked"] and hit["events"][0]["entity_id"] == "plate"
    if op == "game.render.pages":
        frame, = result["frames"]
        assert frame["covered_pixels"] > 0 and frame["duplicate_coverage"] == 0
    if op in ("game.render.capture", "game.render.inspect"):
        captured, = result["items"]
        assert captured["status"] == "succeeded"
        assert set(captured["manifest"]["planes"]) >= {"color", "instance_id", "depth_m"}
    if op in ("game.audio.preview", "game.audio.render"):
        item, = result["items"]
        assert item["first_nonzero_frame"] is not None and item["buses"]["effects"]["gain"] < 1
    if op == "game.audio.apply":
        applied, saved = result["items"][0], reading["items"][0]
        assert applied["plan_id"] == case["parameters"]["plan_id"]
        assert saved["source"]["buses"]["effects"]["gain_db"] == -3
        fields = ("asset_id", "revision")
        return {k: applied[k] for k in fields}, {k: saved[k] for k in fields}
    if op == "game.audio.mix":
        assert reading["items"][0]["audio"]["gain_db"] == -6
        return result["items"], reading["items"]
    if op == "game.render.window":
        assert result["status"] == "running" and reading["status"] == "closed"
        assert result["window_id"] == reading["window_id"]
        assert result["manifest"] == reading["manifest"]
        assert result["presented_frames"] >= 1 and reading["presented_frames"] >= result["presented_frames"]
        def presented(item):
            manifest = item["manifest"]
            assert manifest["window_id"] == item["window_id"]
            assert manifest["snapshot_digest"] == item["snapshot_digest"]
            assert set(manifest["planes"]) >= {"color", "instance_id"}
            return _stable(dict(manifest, window_id="$window"))
        return presented(result), presented(reading)
    if op == "game.render.compare":
        assert result["pass"] and reading["pass"]
    if op.startswith("game.render.") or op == "game.audio.render":
        return _stable(result), _stable(reading)
    return result, reading
