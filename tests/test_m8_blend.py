"""隔離的 Blender 實測。M08-A05 需要 M4 節點版及官方版。"""
import concurrent.futures
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from b3d import B3DError, engine, m8_blend, studio


ROOT = Path(__file__).resolve().parents[1]
CUSTOM = Path(os.environ.get("B3D_M8_ROAD_BLENDER", ROOT / ".runtime/m4/install/blender.exe")).resolve()
OFFICIAL = Path(os.environ.get("B3D_M8_OFFICIAL_BLENDER", ROOT / ".runtime/blender/blender.exe")).resolve()


def _area(asset, key):
    mesh = asset["meshes"][asset["nodes"][key]["mesh"]]
    idx = mesh["indices"]
    points = mesh["positions"]
    area = 0
    for i in range(0, len(idx), 3):
        a, b, c = [points[j] for j in idx[i:i+3]]
        u = [x-y for x, y in zip(b, a)]
        v = [x-y for x, y in zip(c, a)]
        area += .5 * math.hypot(*(u[j-1]*v[j] - u[j]*v[j-1] for j in range(3)))
    return area


@unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1" and OFFICIAL.is_file(),
                     "需要 B3D_TEST_BLENDER=1 與 Blender 4.5+")
class BlenderNative(unittest.TestCase):
    def test_pack(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            src = folder / "paint.blend"
            packed = folder / "self-contained.blend"
            script = """
import bpy
from pathlib import Path
obj = bpy.data.objects['Cube']
mat = bpy.data.materials.new('Paint')
mat.use_nodes = True
obj.data.materials.clear()
obj.data.materials.append(mat)
img = bpy.data.images.new('Cloth', width=2, height=2)
img.filepath_raw = str(Path.cwd() / 'color.png')
img.file_format = 'PNG'
img.save()
tex = mat.node_tree.nodes.new('ShaderNodeTexImage')
tex.image = img
shader = mat.node_tree.nodes.get('Principled BSDF')
mat.node_tree.links.new(tex.outputs['Color'], shader.inputs['Base Color'])
bpy.ops.wm.save_as_mainfile(filepath=str(Path.cwd() / 'paint.blend'))
"""
            subprocess.run([OFFICIAL, "--background", "--factory-startup", "--disable-autoexec",
                            "--threads", "2", "--python-exit-code", "1", "--python-expr", script],
                           cwd=folder, check=True, capture_output=True, timeout=300,
                           env=dict(os.environ, BLENDER_USER_RESOURCES=directory, TEMP=directory, TMP=directory))
            digest = engine._digest(src)
            params = dict(blender=str(OFFICIAL), packed_output=str(packed),
                          pairing={"object:Cube": "block"})
            result = m8_blend.import_asset(src, params)
            self.assertEqual(engine._digest(src), digest)
            self.assertEqual(result["metadata"]["packed_sha256"], engine._digest(packed))
            self.assertEqual(result["dependencies"][0]["path"], "color.png")
            self.assertEqual(len(result["textures"]), 1)
            (folder / "color.png").rename(folder / "moved.png")
            reopened = m8_blend.import_asset(packed, dict(blender=str(OFFICIAL)))
            self.assertFalse(reopened["dependencies"])
            self.assertEqual(reopened["nodes"]["block"]["source"]["b3d_id"], "block")
            self.assertEqual(result["textures"], reopened["textures"])

    @unittest.skipUnless(CUSTOM.is_file(), "需要 M4 GeometryNodeB3DRoad 建置")
    def test_a05(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            road = {"operation": "geometry.road", "parameters": {
                "name": "Route", "lanes": 2, "lane_width": 3, "length": 10}}
            created = studio.run_blender("Access", [road], folder, info=engine.probe_path(CUSTOM))
            key = created["results"][0]["id"]
            src = folder / "scene.blend"
            digest = engine._digest(src)
            params = dict(blender=str(CUSTOM))
            target = dict(params, target_blender=str(OFFICIAL))
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                native = pool.submit(m8_blend.import_asset, src, params)
                denied = pool.submit(m8_blend.import_asset, src, target)
                original = native.result()
                with self.assertRaises(B3DError) as err:
                    denied.result()
            self.assertEqual(err.exception.code, "INCOMPATIBLE_ENGINE")
            self.assertEqual(err.exception.details["missing_nodes"], ["GeometryNodeB3DRoad"])
            self.assertTrue(err.exception.details["can_bake"])
            with self.assertRaises(B3DError) as denied_export:
                m8_blend.export_asset(original, folder / "unapproved.blend", dict(blender=str(OFFICIAL)))
            self.assertEqual(denied_export.exception.code, "INCOMPATIBLE_ENGINE")
            self.assertFalse((folder / "unapproved.blend").exists())
            baked = m8_blend.import_asset(src, dict(target, allow_bake=True))
            self.assertEqual(baked["metadata"]["baked"], ["Route"])
            self.assertEqual(baked["nodes"][key]["source"]["b3d_id"], key)
            record = json.loads(baked["nodes"][key]["source"]["b3d_bake_provenance"])
            self.assertEqual(record["source_sha256"], digest)
            self.assertEqual(record["inputs"]["Lanes"], 2)
            self.assertAlmostEqual(_area(original, key), 60)
            self.assertAlmostEqual(_area(baked, key), 60)
            self.assertEqual(engine._digest(src), digest)
            edited = m8_blend.apply_edits(src, folder / "review.blend",
                                         [dict(entity_id=key, field="position", value=[4, 2, 0])], params)
            self.assertAlmostEqual(_area(edited, key), 60)
            self.assertIn("GeometryNodeB3DRoad", edited["nodes"][key]["source"]["geometry_nodes"])
            self.assertIsNone(edited["nodes"][key]["source"]["b3d_bake_provenance"])
            self.assertEqual(engine._digest(src), digest)
            if os.getenv("B3D_M8_ROAD_REPORT"):
                with Path(os.environ["B3D_M8_ROAD_REPORT"]).open("x", encoding="utf-8") as out:
                    json.dump(dict(id=key, source_before=digest, source_after=engine._digest(src),
                                   before=original, after=baked, edited=edited, denied=err.exception.details,
                                   area_before=_area(original, key), area_after=_area(baked, key)),
                              out, ensure_ascii=False, indent=2)

    def test_reopen(self):
        with tempfile.TemporaryDirectory() as directory:
            params = dict(blender=str(OFFICIAL), scene="Edit")
            src = Path(directory) / "base.blend"
            dest = src.with_name("updated.blend")
            node = dict(parent=None, matrix=[1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1],
                        mesh="plane", materials=["paint"], components={})
            mesh = dict(positions=[[0,0,0], [2,0,0], [0,1,0]], indices=[0,1,2],
                        uv=[[0,0], [1,0], [0,1]], normals=[[0,0,1]] * 3)
            camera = dict(type="perspective", perspective=dict(znear=0.1, zfar=150, yfov=math.pi/2))
            asset = dict(nodes={"a":dict(node, name="A"), "b":dict(node, name="B", parent="a"),
                                "c":dict(node, name="C", mesh=None, materials=[], camera=camera)},
                         meshes={"plane":mesh}, materials={"paint":dict(base_color=[1,0,0,1])}, textures={})
            m8_blend.export_asset(asset, src, params)
            digest = engine._digest(src)
            changes = [dict(entity_id="a", field="position", value=[1,2,3]),
                       dict(entity_id="b", field="base_color", value=[0,0,1,1]),
                       dict(entity_id="b", field="components", value={"switch":False})]
            result = m8_blend.apply_edits(src, dest, changes, params)
            self.assertEqual(result["nodes"]["b"]["parent"], "a")
            self.assertEqual(result["nodes"]["b"]["matrix"], node["matrix"])
            self.assertAlmostEqual(result["nodes"]["c"]["camera"]["lens"], 18)
            self.assertEqual(result["materials"]["paint"]["base_color"], [1,0,0,1])
            self.assertEqual(result["materials"]["instance:b:0"]["base_color"], [0,0,1,1])
            self.assertEqual(result["meshes"]["plane"]["uv"], mesh["uv"])
            self.assertEqual(engine._digest(src), digest)
            with self.assertRaises(B3DError) as err:
                m8_blend.apply_edits(src, src, changes, params)
            self.assertEqual(err.exception.code, "REVISION_CONFLICT")


if __name__ == "__main__":
    unittest.main()
