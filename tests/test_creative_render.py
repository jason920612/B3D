"""以真實 Blender 測試供 studio 使用的輸出步驟。"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import engine


@unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "需設定 B3D_TEST_BLENDER=1")
class OutputTest(unittest.TestCase):
    def test_native_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            env = dict(os.environ, BLENDER_USER_RESOURCES=tmp, TMP=tmp, TEMP=tmp, TMPDIR=tmp)
            cmd = [engine.probe()["path"], "--background", "--factory-startup", "--disable-autoexec",
                   "--threads", "4", "--python-exit-code", "1", "--python", str(Path(__file__).resolve())]
            proc = subprocess.run(cmd, cwd=tmp, env=env, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, timeout=120, creationflags=engine._FLAGS)
            self.assertEqual(proc.returncode, 0, proc.stdout.decode("utf8", "replace")[-2500:])
            output = json.loads((folder / 'results.json').read_text())
            for fmt in ("obj", "glb", "mp4", "png"):
                self.assertEqual(output[fmt]["format"], fmt)
                for path in output[fmt]["files"]:
                    self.assertTrue(Path(path).is_relative_to(folder))
            self.assertEqual(len(output["png"]["files"]), 2)
            self.assertEqual(Path(output["glb"]["path"]).read_bytes()[:4], b'glTF')
            self.assertIn(b'ftyp', Path(output["mp4"]["path"]).read_bytes()[:32])
            self.assertNotEqual(Path(output["front"]["path"]).read_bytes(),
                                Path(output["top"]["path"]).read_bytes())


def _blender():
    import bpy
    from b3d import B3DError
    from b3d.creative_render import execute

    def run(op, **kwargs):
        return execute({"operation": op, "parameters": kwargs}, Path.cwd())

    scene = bpy.context.scene
    scene.frame_set(8)
    original = (scene.camera.name, scene.render.filepath, len(scene.objects), scene.frame_current)
    run("composite.setup", exposure=0.75, glow=True)
    run("composite.setup", exposure=0.5)
    result = {}
    opts = dict(width=128, height=96, samples=1)
    for kind in ("front", "top"):
        result[kind] = run("render.image", angle=kind, focus=["Cube"], frame=2, **opts)
    cube = scene.objects["Cube"]
    for frame, x in ((1, 0), (2, 20)):
        cube.location.x = x
        cube.keyframe_insert("location", frame=frame)
    scene.frame_set(1)
    stills = [run("render.image", angle="camera", frame=i, **opts)["path"] for i in (1, 2)]
    assert scene.frame_current == 1
    # 比較實際像素而非檔案摘要，避免只有檔頭的影格資訊不同仍誤判通過。
    def pixels(path):
        image = bpy.data.images.load(path, check_existing=False)
        colors = image.pixels[:]
        bpy.data.images.remove(image)
        return colors

    first, second = map(pixels, stills)
    assert sum(abs(a-b) for a, b in zip(first, second)) > 20
    for fmt in ("png", "mp4"):
        result[fmt] = run("render.animation", format=fmt, start=1, end=2, **opts)
    for expected, path in zip((first, second), result["png"]["files"]):
        assert sum(abs(a-b) for a, b in zip(expected, pixels(path))) < 10
    scene.frame_set(8)
    for fmt in ("obj", "glb"):
        result[fmt] = run("export.scene", format=fmt)
    try:
        run("render.image", angle="top", focus=["Missing"])
    except B3DError as error:
        assert error.code == "NOT_FOUND"
    else:
        raise AssertionError("無效對象應失敗")
    assert len(bpy.data.scenes) == 1
    assert original == (scene.camera.name, scene.render.filepath, len(scene.objects), scene.frame_current)
    Path("results.json").write_text(json.dumps(result))


if __name__ == "__main__":
    _blender()
