"""以獨立 Blender 行程驗證原生入口的權限、查詢與物件隔離。"""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from b3d import B3DError, engine
from b3d.creative_api import _entry, _set, execute


def _run_blender_checks():
    import bpy

    def run(op, **params):
        r = execute({"operation": "api." + op, "parameters": params}, Path.cwd())
        json.dumps(r, allow_nan=False)
        return r

    cube = bpy.data.objects["Cube"]
    cube["b3d_id"] = "object-1"
    bpy.ops.mesh.primitive_cube_add(location=(8., 8., 8.))
    other = bpy.context.object
    initial = run("get", name=other.name)
    assert initial["type"] == "MESH" and initial["hide_render"] is False
    assert initial["bounds"] == {"min": [7., 7., 7.], "max": [9., 9., 9.]}
    assert run("get", name="object-1", field="name")["value"] == "Cube"
    for field, vec in (("location", [1, 0, 3]), ("scale", [0.5, 1., 1.5]),
                       ("rotation_euler", [0., 0., 0.]), ("dimensions", [2., 2., 2.])):
        result = run("set", name="object-1", field=field, value=vec)
        assert result["value"] == vec, result
    assert run("get", name="Cube")["bounds"]["max"] == [2., 1., 4.]
    for op, smooth in (("object.shade_smooth", True), ("object.shade_flat", False)):
        run("call", name="Cube", operator=op)
        assert all(p.use_smooth == smooth for p in cube.data.polygons)
        assert not any(p.use_smooth for p in other.data.polygons)
        assert bpy.context.object == other
    assert run("get", name=other.name) == initial
    overview = run("coverage", limit=2)
    assert overview["total"] > 200 and overview["next_offset"] == 2
    assert overview["items"] != run("coverage", offset=2, limit=2)["items"]
    assert run("coverage", kind="property", query="dimensions")["total"] > 0
    assert run("describe", identifier="bpy.ops.object.shade_smooth")["supported"]
    assert run("describe", identifier="bpy.types.Object.location")["type"] == "FLOAT"
    assert run("describe", identifier="Object")["properties"]
    assert not run("describe", identifier="wm.open_mainfile")["supported"]
    for op, params, code in (
            ("set", {"name": "Cube", "field": "name", "value": "new"}, "PERMISSION_DENIED"),
            ("call", {"name": "Cube", "operator": "wm.open_mainfile"}, "PERMISSION_DENIED"),
            ("get", {"name": "missing"}, "NOT_FOUND"),
            ("describe", {"identifier": "__dict__"}, "NOT_FOUND")):
        try:
            run(op, **params)
        except B3DError as error:
            assert error.code == code, error.code
        else:
            raise AssertionError((op, params))
    print("native-ok", overview["environment"], overview["total"])


class NativeChecks(unittest.TestCase):
    def test_coverage_is_scoped_to_build_mode_and_evidence(self):
        env = {"build": "4b433dc91dcc", "mode": "headless"}
        self.assertTrue(_entry("operator", "object.shade_flat", env)["verified"])
        self.assertFalse(_entry("operator", "object.delete", env)["verified"])
        for other in (dict(env, mode="gui"), dict(env, build="another")):
            entry = _entry("operator", "object.shade_flat", other)
            self.assertTrue(entry["supported"])
            self.assertFalse(entry["verified"])

    def test_type_and_permission_checks(self):
        for field, value in (("data", [0, 0, 0]), ("scale", [False, 1, 2]),
                             ("rotation_euler", [0., 0., float("nan")]),
                             ("dimensions", [2, -1, 3]), ("location", [1, 2])):
            with self.assertRaises(B3DError):
                _set(None, field, value)

    @unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
    def test_blender_native(self):
        base = Path(__file__).resolve().parents[1]
        blender = engine._locate()
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, BLENDER_USER_RESOURCES=tmp, TMP=tmp, TEMP=tmp, TMPDIR=tmp)
            check = subprocess.run(
                [str(blender), "--background", "--factory-startup", "--disable-autoexec",
                 "--python-exit-code", "1", "--python-expr",
                 "import sys;sys.path.insert(0,sys.argv[-1]);"
                 "from tests.test_creative_api import _run_blender_checks;_run_blender_checks()",
                 "--", str(base)], env=env, cwd=tmp, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(check.returncode, 0, check.stdout.decode("utf-8", "replace"))
            self.assertIn(b"native-ok", check.stdout)
