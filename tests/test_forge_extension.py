import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, forge_extension as ext


SOURCE = Path(__file__).resolve().parents[1] / "examples" / "engine" / "extension"


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.base = self.root / "baseline" / "blender.exe"
        self.base.parent.mkdir()
        self.base.touch()
        self.snapshot = dict(path=str(SOURCE), source_digest="example", executable=str(self.base))

    def test_never_install_into_baseline(self):
        with self.assertRaises(B3DError) as exc:
            ext.build(self.root, self.snapshot, self.base.parent / "candidate", {})
        self.assertEqual(exc.exception.code, "INVALID_ARGUMENT")
        self.assertFalse((self.base.parent / "candidate").exists())

    def test_changed_baseline_refused_before_compiling(self):
        self.snapshot["binary_id"] = "sha256:old"
        with patch.object(ext, "probe", return_value={"available": True}), \
                patch.object(ext.engine, "probe_path", return_value={"available": True, "build_id": "sha256:new"}), \
                self.assertRaises(B3DError) as exc:
            ext.build(self.root, self.snapshot, self.root / "candidate", {})
        self.assertEqual(exc.exception.code, "REVISION_CONFLICT")

    @unittest.skipUnless(os.name == "nt" and os.getenv("B3D_TEST_EXTENSION") == "1",
                         "需要 MSVC、Windows SDK、Blender 與 B3D_TEST_EXTENSION=1")
    def test_real_compiler_failure_then_new_build(self):
        source = self.root / "src"
        shutil.copytree(SOURCE, source)
        system = ext.engine._locate()
        digest = ext.engine._digest(system)
        snapshot = dict(path=str(source), source_digest="broken", executable=str(system))
        output = self.root / "candidate"
        cpp = source / "road.cpp"
        self.assertTrue(ext.build(self.root, snapshot, output, {"preflight": True})["available"])
        self.assertFalse(output.exists())
        cpp.write_text("#error b3d_trial_failure\n", encoding="utf-8")
        with self.assertRaises(B3DError) as exc:
            ext.build(self.root, snapshot, self.root / "broken", {})
        self.assertEqual(exc.exception.code, "BUILD_FAILED")
        self.assertIn("b3d_trial_failure", exc.exception.details["tail"])
        self.assertFalse((self.root / "broken/runtime").exists())
        cpp.write_text((SOURCE / "road.cpp").read_text(encoding="utf-8").replace(
            "bend_gain = 0.5;", "bend_gain = 1.0;"), encoding="utf-8")
        snapshot["source_digest"] = "fixed"
        info = ext.build(self.root, snapshot, output, {})
        self.assertFalse(system.samefile(info["path"]))
        self.assertEqual(digest, ext.engine._digest(system))
        exe = info["path"]
        env = dict(os.environ, BLENDER_USER_RESOURCES=str(self.root / "user"),
                   TEMP=str(self.root), TMP=str(self.root))
        scene = self.root / "road.blend"
        def run(files, expr):
            subprocess.run([exe, "-b", "--factory-startup", "--disable-autoexec", *files,
                            "--python-exit-code", "9", "--python-expr", "import bpy; " + expr],
                           creationflags=subprocess.CREATE_NO_WINDOW, env=env,
                           cwd=self.root, timeout=120, check=True)
        run([], f"bpy.ops.mesh.b3d_road(bend=2); bpy.ops.wm.save_as_mainfile(filepath={str(scene)!r})")
        run([str(scene)], "o=bpy.data.objects['B3D Road']; "
            "assert o['b3d_bend_gain']==1 and len(o.data.vertices)==10 and len(o.data.polygons)==4; "
            "assert abs(o.data.vertices[2].co.x + 1)<1e-6; "
            "assert abs(sum(p.area for p in o.data.polygons)-60)<1e-5")
