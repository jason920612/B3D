"""glTF 內嵌二進位資料轉為 M13 動畫編譯輸入。"""
import base64
import json
from pathlib import Path
import struct
import tempfile
import unittest

from b3d import B3DError
from b3d.m13_gltf import import_animation


def fixture(joint=0, *, mesh=False, indices=(2, 0, 1), component=5123, mode=4):
    data = bytearray()
    views, accessors = [], []

    def add(shape, values, count=1, kind=5126):
        block = struct.pack("<" + {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[kind] * len(values), *values)
        views.append({"buffer": 0, "byteOffset": len(data), "byteLength": len(block)})
        data.extend(block)
        accessors.append({"bufferView": len(views)-1, "type": shape, "componentType": kind, "count": count})
        return len(accessors)-1

    attrs = {"POSITION": add("VEC3", [0, 1, 2]),
             "JOINTS_0": add("VEC4", [joint, 0, 0, 0], kind=5121),
             "WEIGHTS_0": add("VEC4", [1, 0, 0, 0])}
    targets = [{"POSITION": add("VEC3", [0, .1, 0])}]
    times = add("SCALAR", [0, .5], 2)
    linear = add("VEC3", [0, 0, 0, 0, 2, 1], 2)
    cubic = add("SCALAR", [0, 0, 2, 0, 1, 0], 6)
    step = add("VEC4", [0, 0, 0, 1, 0, 1, 0, 0], 2)
    inverse = add("MAT4", [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, -1, 0, 1])
    samplers = [{"input": times, "output": idx, "interpolation": method}
                for idx, method in [(linear, "LINEAR"), (cubic, "CUBICSPLINE"), (step, "STEP")]]
    channels = [{"sampler": i, "target": {"node": j, "path": k}} for i, (j, k) in
                enumerate([(1, "translation"), (0, "weights"), (1, "rotation")])]
    primitives = [{"attributes": attrs, "targets": targets}]
    if mesh:
        count = 4 if mode in (5, 6) else 3
        geometry = {"POSITION": add("VEC3", [0, 0, 0, 1, 0, 0, 0, 1, 0, 1, 1, 0][:count*3], count),
                    "NORMAL": add("VEC3", [0, 0, 1]*count, count),
                    "JOINTS_0": add("VEC4", [0]*4*count, count, 5121),
                    "WEIGHTS_0": add("VEC4", [1, 0, 0, 0]*count, count)}
        primitive = {"attributes": geometry, "targets": [{}], "mode": mode}
        primitives.append(primitive)
        if indices is not None:
            primitives.append(dict(primitive, indices=add("SCALAR", indices, len(indices), component)))
    return {"asset": {"version": "2.0"}, "nodes": [{"mesh": 0, "skin": 0}, {"name": "ankle"}],
            "skins": [{"joints": [1], "inverseBindMatrices": inverse}],
            "meshes": [{"primitives": primitives}],
            "animations": [{"channels": channels, "samplers": samplers}],
            "buffers": [{"byteLength": len(data), "uri": "data:application/octet-stream;base64," +
                         base64.b64encode(data).decode()}], "bufferViews": views, "accessors": accessors}


class AnimationInput(unittest.TestCase):
    def read(self, doc):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "guard.gltf"
            path.write_text(json.dumps(doc), encoding="utf8")
            return import_animation(path, {})

    def test_morph_skin_and_sampler(self):
        p = self.read(fixture())
        sk = p["skeleton_ref"]
        self.assertNotIn("indices", sk)
        self.assertEqual(sk["joint_nodes"], [1])
        self.assertEqual(sk["bones"][0]["inverse_bind"][11], -1)
        self.assertEqual(sk["vertices"][0]["position"], [0, -2, 1])
        self.assertEqual(sk["vertices"][0]["joints"][0], "node.1")
        frames = p["clip_refs"][0]["samples"]
        self.assertEqual(len(frames), 31)
        self.assertEqual(frames[15]["bones"]["node.1"]["translation"], [0, -.5, 1])
        self.assertEqual(frames[15]["curves"]["node.0.morph.0"], .625)
        self.assertEqual(frames[29]["bones"]["node.1"]["rotation"], [0, 0, 0, 1])
        self.assertEqual(frames[30]["bones"]["node.1"]["rotation"], [0, 0, 1, 0])

    def test_invalid_joint(self):
        with self.assertRaises(B3DError) as e:
            self.read(fixture(3))
        self.assertEqual(e.exception.code, "INVALID_ARGUMENT")

    def test_topology_and_normals(self):
        for component in (5121, 5123, 5125):
            with self.subTest(component=component):
                sk = self.read(fixture(mesh=True, component=component))["skeleton_ref"]
                self.assertEqual(sk["indices"], [1, 2, 3, 6, 4, 5])
                self.assertNotIn("normal", sk["vertices"][0])
                self.assertEqual([v["normal"] for v in sk["vertices"][1:]], [[0, -1, 0]]*6)

    def test_strip_fan_and_points(self):
        for mode, expected in ((5, [1, 2, 3, 3, 2, 4]), (6, [1, 2, 3, 1, 3, 4]), (0, [])):
            with self.subTest(mode=mode):
                sk = self.read(fixture(mesh=True, indices=None, mode=mode))["skeleton_ref"]
                self.assertEqual(sk.get("indices", []), expected)

    def test_invalid_triangle_indices(self):
        for indices in ((0, 1, 3), (1, 2)):
            with self.subTest(indices=indices), self.assertRaises(B3DError) as e:
                self.read(fixture(mesh=True, indices=indices))
            self.assertEqual(e.exception.code, "INVALID_ARGUMENT")

    def test_invalid_normal_count(self):
        doc = fixture(mesh=True)
        normal = doc["meshes"][0]["primitives"][1]["attributes"]["NORMAL"]
        doc["accessors"][normal]["count"] = 2
        with self.assertRaises(B3DError) as e:
            self.read(doc)
        self.assertEqual(e.exception.code, "INVALID_ARGUMENT")

    def test_unsupported_scale(self):
        doc = fixture()
        doc["nodes"][1]["scale"] = [1, 2, 1]
        with self.assertRaises(B3DError) as e:
            self.read(doc)
        self.assertEqual(e.exception.code, "CAPABILITY_UNAVAILABLE")
