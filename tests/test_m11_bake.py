"""M11 烘焙契約、材質限制與隔離工作區。實跑 Blender 另以環境變數明選。"""
import json
import copy
import math
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
from types import SimpleNamespace as Node
import unittest
from unittest.mock import patch

from b3d import B3DError, engine, game, m11_bake, m8_store, store
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from b3d.m11_bake_graph import inspect_input, texture, verify_uv
from tests.test_cli import invoke


class BakeContract(unittest.TestCase):
    def test_cli(self):
        shown = example("game.material.bake")
        req = parse_flags(shlex.split(shown["cli"])[1:-1], "example")
        validate(req)
        self.assertEqual(req, shown["request"])
        p = req["parameters"]
        src = p["sources"][0]
        for bad in (dict(allow_bake=False), dict(height=4096),
                    dict(sources=[src, src]), dict(sources=[dict(src, path="other.blend")]),
                    dict(sources=[dict(src, channels=["combined"])]),
                    dict(sources=[dict(src, channels=["opacity"])]),
                    dict(sources=[dict(src, channels=["emission"])])):
            with self.subTest(bad=bad), self.assertRaises(B3DError):
                validate(dict(req, parameters=dict(p, **bad)))

    def test_uv(self):
        lower = ((0, 0), (1, 0), (0, 1))
        upper = ((1, 1), (0, 1), (1, 0))
        verify_uv([lower, upper])
        for bad in ([lower, lower], [lower, ((0, 0), (.4, .2), (.1, .4))],
                    [((0, 0), (.5, .5), (1, 1))], [((0, 0), (1, 0), (1, 1.1))], []):
            with self.subTest(bad=bad), self.assertRaises(B3DError):
                verify_uv(bad)

    def test_view_dependent(self):
        def pin(kind, output, inputs=()):
            n = Node(name=kind, type=kind, inputs=inputs, mute=False)
            return Node(is_linked=True, links=[Node(from_node=n, from_socket=Node(name=output))])

        for op, output in (("LAYER_WEIGHT", "Facing"), ("FRESNEL", "Fac"), ("LIGHT_PATH", "Is Camera Ray"),
                           ("CAMERA", "View Vector"), ("TEX_COORD", "Camera"), ("TEX_COORD", "Reflection"),
                           ("GROUP", "Color"), ("SCRIPT", "Color")):
            with self.subTest(op=op), self.assertRaises(B3DError) as failure:
                inspect_input(pin("MATH", "Value", [pin(op, output)]), "UVMap", "base_color")
            self.assertEqual(failure.exception.code, "MATERIAL_UNSUPPORTED")
            self.assertEqual(failure.exception.details["node"], op)
        self.assertEqual(inspect_input(pin("TEX_COORD", "UV"), "UVMap", "roughness")[0]["socket"], "UV")

    def test_texels(self):
        rgba = [.18, .18, .18, 1, .5, .5, .5, 1]
        self.assertEqual(texture("base_color", rgba, 1, 2)["pixels"], [[[.18]*3], [[.5]*3]])
        self.assertEqual(texture("metallic", rgba, 1, 2)["pixels"], [[.18], [.5]])
        self.assertEqual(texture("emission", rgba, 1, 2, 10)["pixels"][1], [[5]*3])
        for x in (-.1, 1.01, math.inf, math.nan):
            with self.subTest(x=x), self.assertRaises(B3DError):
                texture("base_color", [x, x, x, 1], 1, 1)

    def test_cancel_and_source_conflict(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "studio"
            store.init(root, "studio")
            dest = game.data_root(root, "main")
            src = root / "asset.blend"
            src.write_bytes(b"first")
            req = copy.deepcopy(example("game.material.bake")["request"])
            req["request_id"] = "game_" + "a"*32
            selection = req["parameters"]["sources"][0]
            selection.pop("asset_id")
            selection.pop("revision")
            selection.update(path=src.name, source_digest=engine._digest(src))
            dest.mkdir(parents=True, exist_ok=True)
            flag = dest / (req["request_id"] + ".cancel")
            flag.touch()
            with self.assertRaises(B3DError) as fail:
                m11_bake.execute(root, req)
            self.assertEqual(fail.exception.code, "CANCELLED")
            flag.unlink()
            src.write_bytes(b"second")
            with self.assertRaises(B3DError) as fail:
                m11_bake.execute(root, req)
            self.assertEqual(fail.exception.code, "REVISION_CONFLICT")
            self.assertFalse((dest/"lighting"/"materials").exists())

    def test_batch_cancel_after_staging(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "studio"
            store.init(root, "studio")
            dest = game.data_root(root, "main")
            src = root / "asset.blend"
            src.write_bytes(b"test-only")
            req = copy.deepcopy(example("game.material.bake")["request"])
            req["request_id"] = "game_" + "b"*32
            selection = req["parameters"]["sources"][0]
            selection.pop("asset_id")
            selection.pop("revision")
            selection.update(path=src.name, source_digest=engine._digest(src))
            req["parameters"]["sources"].append(dict(selection, material_id="post"))
            dest.mkdir(parents=True, exist_ok=True)
            flag = dest / (req["request_id"] + ".cancel")

            def staged(path, request):
                self.assertEqual(request["parameters"]["material_ids"], ["rail", "post"])
                self.assertNotEqual(dest, path)
                payload = b"staged"
                key = m8_store.digest(payload)
                m8_store.write(path/"lighting"/"materials"/f"candidate-{key}.json", payload)
                flag.touch()
                return {"candidate": key}

            def fake_worker(*args):
                return dict(report={"dependencies": []}, graph={"nodes": []})

            with patch.object(m11_bake.m8_blend, "resolve", return_value={"build_id": "fake"}), \
                    patch.object(m11_bake, "_worker", side_effect=fake_worker), \
                    patch.object(game, "_send", side_effect=staged), self.assertRaises(B3DError) as fail:
                m11_bake.execute(root, req)
            self.assertEqual(fail.exception.code, "CANCELLED")
            self.assertFalse((dest/"lighting"/"materials").exists())


# 使用同一張圖建立兩種照明、曝光、視角相依負例及 M8 直連貼圖來源。
FIXTURE = """
import bpy
from pathlib import Path
folder = Path.cwd()
startup_materials = list(bpy.data.materials)
for startup_material in startup_materials:
    startup_material.use_fake_user = True
obj = bpy.data.objects["Cube"]
mesh = bpy.data.meshes.new("Card")
mesh.from_pydata([(-1,-1,0), (1,-1,0), (1,1,0), (-1,1,0)], [], [(0,1,2,3)])
uv = mesh.uv_layers.new(name="UVMap")
for i, p in enumerate([(0,0),(1,0),(1,1),(0,1)]):
    uv.data[i].uv = p
obj.data = mesh
obj.name = 'Rail'
mat = bpy.data.materials.new('Metal')
mat.use_nodes = True
obj.data.materials.append(mat)
tree = mat.node_tree
bsdf = tree.nodes.get('Principled BSDF')
im = bpy.data.images.new('External', width=2, height=2)
im.pixels[:] = [.25, .25, .25, 1.] * 4
im.file_format = 'PNG'
im.filepath_raw = str(folder / 'paint.png')
im.save()
tex = tree.nodes.new('ShaderNodeTexImage')
tex.image = im
tree.links.new(tex.outputs['Color'], bsdf.inputs['Base Color'])
bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'factory.blend'))
for startup_material in startup_materials:
    bpy.data.materials.remove(startup_material, do_unlink=True)
bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'direct.blend'))
uv = tree.nodes.new('ShaderNodeTexCoord')
sep = tree.nodes.new('ShaderNodeSeparateXYZ')
split = tree.nodes.new('ShaderNodeMath')
split.operation = 'GREATER_THAN'
split.inputs[1].default_value = .5
mix = tree.nodes.new('ShaderNodeMixRGB')
mix.inputs[1].default_value = (.18, .18, .18, 1)
mix.inputs[2].default_value = (.5, .5, .5, 1)
tree.links.new(uv.outputs['UV'], sep.inputs[0])
tree.links.new(sep.outputs['Y'], split.inputs[0])
tree.links.new(split.outputs[0], mix.inputs[0])
tree.links.new(mix.outputs[0], bsdf.inputs['Base Color'])
bsdf.inputs['Roughness'].default_value = .35
bsdf.inputs['Metallic'].default_value = .3
bsdf.inputs['Alpha'].default_value = .6
bsdf.inputs['Emission Color'].default_value = (.1, .2, .3, 1)
bsdf.inputs['Emission Strength'].default_value = 2.
bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'procedural.blend'))
bpy.data.objects["Light"].data.energy = 5000
bpy.context.scene.view_settings.exposure = 4
bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'relit.blend'))
fresnel = tree.nodes.new('ShaderNodeFresnel')
tree.links.new(fresnel.outputs[0], bsdf.inputs['Base Color'])
bpy.ops.wm.save_as_mainfile(filepath=str(folder / 'view.blend'))
"""


@unittest.skipUnless(os.environ.get("B3D_TEST_BLENDER") == "1" and os.environ.get("B3D_M11_BINARY"),
                     "需明選 B3D_TEST_BLENDER=1 與 B3D_M11_BINARY")
class BakeIntegration(unittest.TestCase):
    def test_copy_bake(self):
        blender = Path(os.environ.get("B3D_M8_OFFICIAL_BLENDER", ".runtime/blender/blender.exe")).resolve(strict=True)
        binary = Path(os.environ["B3D_M11_BINARY"]).resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(game._HOSTS, game=binary), patch.object(game, "BINARY", binary):
            root = Path(tmp) / "測試"
            store.init(root, "studio")
            subprocess.run([blender, "--background", "--factory-startup", "--disable-autoexec",
                            "--threads", "2", "--python-exit-code", "1", "--python-expr", FIXTURE],
                           cwd=root, check=True, capture_output=True, timeout=240,
                           env=dict(os.environ, BLENDER_USER_RESOURCES=tmp, TEMP=tmp, TMP=tmp))
            digests = {f.name: engine._digest(f) for f in root.iterdir() if f.suffix in (".blend", ".png")}
            dest = game.data_root(root, "main") / "lighting" / "materials"

            def bake(source, channels, expect=None, **extra):
                src = dict(source, scene="Scene", entity_id="object:Rail", material_id="rail", slot=0,
                           channels=channels, frame=1, uv="UVMap", **extra)
                code, packet = invoke("game", "material", "bake", "--allow-bake", "true", "--width", "8",
                                      "--height", "8", "--profiles", '["G1"]', "--sources", json.dumps([src]),
                                      "--blender", str(blender), "--workspace", str(root))
                if expect:
                    self.assertEqual(packet["error"]["code"], expect, packet)
                    return
                self.assertEqual(code, 0, packet)
                return packet["result"]

            def raw(name):
                return dict(path=name, source_digest=digests[name])

            outputs = []
            for filename in ("procedural.blend", "relit.blend"):
                result = bake(raw(filename), ["base_color", "metallic", "roughness", "opacity", "normal", "emission"],
                              coverage="blend", emission_cd_m2_per_unit=10.)
                report = result["bakes"][0]
                self.assertEqual(report["frame"], 1)
                self.assertEqual(report["source_digest"], digests[filename])
                candidate = result["candidate"]
                graph = json.loads(m8_store.load(dest / f"candidate-{candidate}.json", candidate))
                values = {n["id"]: n["pixels"] for n in graph["entries"]["rail"]["graph"]["nodes"] if n["op"] == "texture"}
                self.assertAlmostEqual(values["tex_base_color"][1][1][0], .18, places=4)
                self.assertAlmostEqual(values["tex_base_color"][-2][1][0], .5, places=4)
                preview = result["materials"][0]["preview"]
                self.assertAlmostEqual(preview["base_color"][0], .5, places=4)
                self.assertAlmostEqual(preview["metallic"], .3, places=4)
                self.assertAlmostEqual(preview["roughness"], .35, places=4)
                self.assertAlmostEqual(preview["opacity"], .6, places=4)
                self.assertAlmostEqual(preview["normal"][2], 1., places=4)
                self.assertAlmostEqual(preview["emission"][1], 4., places=4)
                outputs.append(values)
            self.assertEqual(outputs[0], outputs[1])
            def native(*args):
                code, packet = invoke("game", *args, "--workspace", str(root))
                self.assertEqual(code, 0, packet)
                return packet["result"]

            instance = native("runtime", "create", "reef", "--fixture", "counter")["items"][0]
            views = [dict(world_id="reef", instance_id=instance["instance_id"], tick=0, camera_id="ray8")]
            lights = dict(candidate=candidate, bindings={"ray/plane": "rail"}, lights=[])
            shot = native("render", "capture", "reef", "--views", json.dumps(views), "--planes", '["scene_linear"]',
                          "--width", "8", "--height", "8", "--shading", "lit", "--lighting", json.dumps(lights))
            sample = native("render", "inspect", "--task-id", shot["task_id"], "--pixel", "[4,4]")["layers"][0]
            self.assertEqual(sample["material"], "rail")
            self.assertAlmostEqual(sample["roughness"], .35, places=4)
            self.assertAlmostEqual(sample["emission"][1], 4., places=4)
            before = set(dest.glob("candidate-*.json"))
            bake(raw("view.blend"), ["base_color"], expect="MATERIAL_UNSUPPORTED")
            self.assertEqual(set(dest.glob("candidate-*.json")), before)
            factory = bake(raw("factory.blend"), ["base_color"])
            self.assertEqual(factory["bakes"][0]["dependencies"], [{"path": "paint.png", "sha256": digests["paint.png"]}])
            (root / "restricted").mkdir()
            bake(raw("factory.blend"), ["base_color"], expect="MISSING_DEPENDENCY", dependency_root="restricted")
            code, packet = invoke("game", "asset", "import", "coast", "--format", "blend", "--path",
                                  "direct.blend", "--idempotency-key", "m11-source",
                                  "--blender", str(blender), "--workspace", str(root))
            self.assertEqual(code, 0, packet)
            rev = packet["result"]["items"][0]["revision"]
            pinned = bake(dict(asset_id="coast", revision=rev), ["base_color"])
            self.assertEqual(pinned["bakes"][0]["revision"], rev)
            self.assertTrue(pinned["bakes"][0]["source_nodes"]["base_color"])
            self.assertEqual(digests, {name: engine._digest(root/name) for name in digests})
            if "B3D_M11_REPORT" in os.environ:
                report = dict(source_digests=digests, bake=result, m8=pinned, inspected=sample,
                              low=outputs[0]["tex_base_color"][1][1], high=outputs[0]["tex_base_color"][-2][1],
                              paired_textures_equal=outputs[0] == outputs[1])
                with Path(os.environ["B3D_M11_REPORT"]).open("x", encoding="utf-8") as stream:
                    json.dump(report, stream, indent=2, ensure_ascii=False)
