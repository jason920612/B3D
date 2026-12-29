"""M2 資產套用、版本隔離及真實場景驗收。"""

import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import B3DError, city, engine
from b3d.assets_render import materialize


class AssetRenderTests(unittest.TestCase):
    def test_thread_budget(self):
        for requested, expected in (("0", 1), ("2", 2), ("128", 8), ("bad", 8)):
            with patch.dict(os.environ, B3D_WORKER_THREADS=requested), patch.object(os, "cpu_count", return_value=16):
                self.assertEqual(engine._threads(), expected)

    def test_never_overwrite_original(self):
        with TemporaryDirectory() as folder:
            original = Path(folder) / "scene.blend"
            original.write_bytes(b"original")
            with self.assertRaises(B3DError) as error:
                materialize({"blend": str(original)}, [], original.parent)
            self.assertEqual(error.exception.code, "REVISION_CONFLICT")
            self.assertEqual(original.read_bytes(), b"original")

    def test_changed_asset_adapter_refuses_rebuild(self):
        with TemporaryDirectory() as folder, patch.object(engine, "_require", return_value={"asset_adapter_id": "new"}):
            with self.assertRaises(B3DError) as error:
                engine.build({"engine": {"asset_adapter_id": "old"}, "bindings": [{}]}, Path(folder))
            self.assertEqual(error.exception.code, "REVISION_CONFLICT")

    @unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
    def test_native_binding_and_restore(self):
        source = Path(__file__).resolve().parents[1] / "examples" / "city" / "world.json"
        data = json.loads(source.read_text(encoding="utf-8"))
        data["parameters"]["population"]["value"] = 200
        model = city.evaluate(data)
        model["bindings"] = [{"target": model["buildings"][0]["id"], "world_id": model["world_id"],
                              "asset_id": "shared", "version": "v1", "color": "#FF0080"}]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = engine.build(model, root / "套色")
            before = engine._digest(Path(original["blend"]))
            restored = materialize(original, [], root / "還原")
            self.assertEqual(engine._digest(Path(original["blend"])), before)
            # 重開兩個版本，直接檢查有效材質與底層共用色票，而非僅檢查 CLI 回傳資料。
            code = """
import bpy,sys
def houses():
    return sorted((o for o in bpy.context.scene.objects if "facade" in o),key=lambda o:o["b3d_id"])
first,second=houses()
assert first["b3d_asset_id"] == "shared" and first["b3d_asset_version"] == "v1"
assert "b3d_asset_id" not in second
assert second.material_slots[0].material.name == "brick"
assert first.data.materials[0].name == "blue"
for a,b in zip(first.material_slots[0].material.diffuse_color, (1.,0.,.2158605,1.)):
    assert abs(a-b)<1e-6
bpy.ops.wm.open_mainfile(filepath=sys.argv[-1],load_ui=False,use_scripts=False)
first,second=houses()
assert "b3d_asset_id" not in first
assert first.material_slots[0].material.name == "blue"
assert second.material_slots[0].material.name == "brick"
"""
            check = subprocess.run([original["engine"]["path"], "--background", "--factory-startup",
                                    "--disable-autoexec", original["blend"], "--python-exit-code", "1",
                                    "--python-expr", code, "--", restored["blend"]],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=90,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.assertEqual(check.returncode, 0, check.stdout.decode("utf-8", "replace"))
