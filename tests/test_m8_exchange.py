"""M08-A03 獨立程序可重現的靜態交換與拒絕發布驗收。"""
from hashlib import sha256
import importlib.util
import json
import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from b3d import B3DError
from b3d.m8_exchange import IDENTITY, export_asset, import_asset, mul


PNG = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
USD = importlib.util.find_spec("pxr") is not None


def ruler():
    def node(parent=None, tx=0):
        transform = IDENTITY.copy()
        transform[3] = tx
        transform[0] = -1 if parent else 1
        return dict(name="尺", parent=parent, visible=True, matrix=transform, mesh="ruler" if parent else None,
                    materials=["paint"] if parent else [], source={}, components={})

    return dict(nodes={"A": node("P", 2), "P": node(None, 5), "B": node("P", 7)},
                meshes={"ruler": dict(positions=[[0, 0, 0], [2, 0, 0], [0.25, 0.5, 0]],
                                      indices=[0, 1, 2], normals=[[0, 0, 1]] * 3,
                                      uv=[[0, 0], [1, 0], [0, 1]], slots=[0])},
                materials={"paint": dict(base_color=[0.25, 0.5, 0.75, 1], texture="pixel", metallic=0.25, roughness=0.5)},
                textures={"pixel": dict(mime="image/png", data=PNG)})


class ExchangeTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def check_ruler(self, asset):
        self.assertEqual(set(asset["nodes"]), {"A", "P", "B"})
        self.assertEqual(len(asset["meshes"]), 1)
        geom = asset["meshes"]["ruler"]
        self.assertEqual(geom["indices"], [0, 1, 2])
        self.assertEqual(geom["normals"], [[0, 0, 1]] * 3)
        self.assertEqual(geom["uv"], [[0, 0], [1, 0], [0, 1]])
        for key, tx in [("A", 7), ("B", 12)]:
            obj = asset["nodes"][key]
            self.assertEqual(obj["parent"], "P")
            self.assertEqual(obj["mesh"], "ruler")
            self.assertEqual(obj["materials"], ["paint"])
            tr = mul(asset["nodes"]["P"]["matrix"], obj["matrix"])
            points = [[sum((v + [1])[j] * tr[i*4+j] for j in range(4)) for i in range(3)]
                      for v in geom["positions"]]
            expected = [[tx, 0, 0], [tx-2, 0, 0], [tx-0.25, 0.5, 0]]
            self.assertLessEqual(max(math.dist(a, b) for a, b in zip(points, expected)), 0.0001)
            self.assertLess(tr[0] * tr[5] * tr[10], 0)  # 鏡射保留到繪製，未再倒置索引。
        paint = asset["materials"]["paint"]
        self.assertEqual(paint["base_color"], [0.25, 0.5, 0.75, 1])
        self.assertEqual(asset["textures"][paint["texture"]]["data"], PNG)

    def round_trip(self, fmt):
        path = self.root / ("公尺." + fmt)
        export_asset(ruler(), path, {})
        before = sha256(path.read_bytes()).hexdigest()
        asset = import_asset(path, {})
        self.check_ruler(asset)
        dest = self.root / ("副本." + fmt)
        export_asset(asset, dest, {})
        self.check_ruler(import_asset(dest, {}))
        self.assertEqual(sha256(path.read_bytes()).hexdigest(), before)
        with self.assertRaises(B3DError):
            export_asset(asset, dest, {})
        return path

    def test_glb(self):
        self.round_trip("glb")

    def test_external(self):
        path = self.round_trip("gltf")
        doc = json.loads(path.read_bytes())
        self.assertTrue(path.with_suffix(".bin").exists())
        raw = path.with_suffix(".bin").read_bytes()
        attrs = doc["meshes"][0]["primitives"][0]["attributes"]
        accessor = doc["accessors"][attrs["POSITION"]]
        offset = doc["bufferViews"][accessor["bufferView"]]["byteOffset"]
        self.assertEqual(struct.unpack_from("<3f", raw, offset+24), (0.25, 0, -0.5))
        accessor = doc["accessors"][attrs["TEXCOORD_0"]]
        offset = doc["bufferViews"][accessor["bufferView"]]["byteOffset"]
        self.assertEqual(struct.unpack_from("<2f", raw, offset), (0, 1))
        doc["images"] = [{"uri": "missing.png"}]
        path.write_text(json.dumps(doc))
        with self.assertRaises(B3DError) as failure:
            import_asset(path, {})
        self.assertEqual(failure.exception.code, "MISSING_DEPENDENCY")
        self.assertEqual(failure.exception.details["chain"][-1], "missing.png")
        doc["extensionsRequired"] = ["unknown_required"]
        path.write_text(json.dumps(doc))
        with self.assertRaises(B3DError) as failure:
            import_asset(path, {})
        self.assertEqual(failure.exception.details["extensionsRequired"], ["unknown_required"])

    def test_ambiguous_ids(self):
        path = self.root / "pair.gltf"
        export_asset(ruler(), path, {})
        doc = json.loads(path.read_bytes())
        for n in doc["nodes"]:
            del n["extras"]
        path.write_text(json.dumps(doc))
        original = import_asset(path, {})
        with self.assertRaises(B3DError) as failure:
            import_asset(path, {"previous": original})
        self.assertEqual(failure.exception.code, "REVISION_CONFLICT")
        fixed = import_asset(path, {"previous": original, "pairing": original["metadata"]["pairing"]})
        self.assertEqual(original["nodes"], fixed["nodes"])

    def test_invalid_data(self):
        path = self.root / "invalid.gltf"
        export_asset(ruler(), path, {})
        original = json.loads(path.read_bytes())
        with self.assertRaises(B3DError) as failure:
            import_asset(path, {"dependency_root": str(self.root / "restricted")})
        self.assertEqual(failure.exception.code, "PERMISSION_DENIED")
        for obj, field, value in [("nodes", "matrix", [0]*16), ("accessors", "byteOffset", -1),
                                  ("bufferViews", "byteLength", 999999), ("nodes", "mesh", -1)]:
            doc = json.loads(json.dumps(original))
            doc[obj][0][field] = value
            path.write_text(json.dumps(doc))
            with self.assertRaises(B3DError):
                import_asset(path, {})
        accessor = original["accessors"][original["meshes"][0]["primitives"][0]["indices"]]
        offset = original["bufferViews"][accessor["bufferView"]]["byteOffset"]
        path.write_text(json.dumps(original))
        with path.with_suffix(".bin").open("r+b") as stream:
            stream.seek(offset)
            stream.write(struct.pack("<I", 3))
        with self.assertRaises(B3DError) as failure:
            import_asset(path, {})
        self.assertIn("indices", failure.exception.details["path"])

    @skipUnless(USD, "需安裝 usd-core")
    def test_usd_composition(self):
        model = self.root / "model.usda"
        model.write_text('''#usda 1.0
def Xform "Model" (
    variants = {string shape = "small"}
    prepend variantSets = "shape"
) {
    variantSet "shape" = {
        "small" {}
        "large" {
            double3 xformOp:translate.timeSamples = {1: (0, 0, 100), 2: (0, 0, 200)}
            uniform token[] xformOpOrder = ["xformOp:translate"]
        }
    }
}
''')
        path = self.root / "root.usda"
        path.write_text('''#usda 1.0
def Xform "Root" (
    prepend payload = @./model.usda@</Model>
) {}
''')
        before = path.read_bytes(), model.read_bytes()
        asset = import_asset(path, {"variants": {"/Root": {"shape": "large"}}, "frame": 2})
        meta = asset["metadata"]
        self.assertEqual(meta["variants"]["/Root"]["shape"], "large")
        self.assertEqual(meta["payloads"], ["/Root"])
        self.assertTrue(meta["default_units"] and meta["default_axis"])
        self.assertEqual(meta["meters_per_unit"], 0.01)
        self.assertEqual(len(asset["dependencies"]), 2)
        node = next(iter(asset["nodes"].values()))
        self.assertEqual(math.hypot(*node["matrix"][3:12:4]), 2)
        self.assertEqual((path.read_bytes(), model.read_bytes()), before)
        model.unlink()
        with self.assertRaises(B3DError) as failure:
            import_asset(path, {})
        self.assertEqual(failure.exception.code, "MISSING_DEPENDENCY")

    @skipUnless(USD, "需安裝 usd-core")
    def test_usd_meters(self):
        self.round_trip("usda")
        self.round_trip("usdc")

    @skipUnless(USD, "需安裝 usd-core")
    def test_usd_cm(self):
        from pxr import Usd, UsdGeom
        path = self.root / "cm.usda"
        export_asset(ruler(), path, {})
        stage = Usd.Stage.Open(str(path))
        UsdGeom.SetStageMetersPerUnit(stage, 0.01)
        UsdGeom.SetStageUpAxis(stage, "Y")
        geom = UsdGeom.Mesh(stage.GetPrimAtPath("/Geometry/G0"))
        geom.GetPointsAttr().Set([(0, 0, 0), (200, 0, 0), (25, 0, -50)])
        geom.GetNormalsAttr().Set([(0, 1, 0)] * 3)
        for prim in stage.Traverse():
            xf = UsdGeom.Xformable(prim)
            if xf:
                matrix = xf.GetLocalTransformation()
                matrix.SetTranslateOnly(matrix.ExtractTranslation() * 100)
                xf.GetOrderedXformOps()[0].Set(matrix)
        stage.GetRootLayer().Save()
        asset = import_asset(path, {})
        self.check_ruler(asset)
        self.assertEqual(asset["metadata"]["meters_per_unit"], 0.01)
        copy = self.root / "normalized.usda"
        export_asset(asset, copy, {})
        self.check_ruler(import_asset(copy, {}))

