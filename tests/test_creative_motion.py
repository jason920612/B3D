"""材質、攝影與逐影格軌跡的輸入及原生檔持久性測試。"""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from b3d import B3DError, engine
from b3d.creative_motion import _color, _keys


class MotionTests(unittest.TestCase):
    def test_hex_and_linear(self):
        self.assertAlmostEqual(_color("#808080")[0], 0.2158605, places=6)
        self.assertEqual(_color([0.5] * 3), [0.5] * 3)
        for color in ("#aa", [1, 2, 3], [0, False, 1]):
            with self.assertRaises(B3DError):
                _color(color)

    def test_bad_track(self):
        item = {"frame": 1, "location": [0, 0, 0]}
        for frames in ([], [item, item], [{"frame": 1}], [{"frame": 2, "scale": [1, 2]}],
                       [{"frame": 3, "location": [float("nan"), 1, 2]}]):
            with self.assertRaises(B3DError):
                _keys({"frames": frames})

    @unittest.skipUnless(os.getenv("B3D_TEST_BLENDER") == "1", "請指定 B3D_TEST_BLENDER=1")
    def test_reopen_and_replace_location(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = f"import sys; sys.path.insert(0, {str(Path(__file__).resolve().parents[1])!r})\n"
            code += """
from b3d.creative_motion import execute
import bpy
from pathlib import Path
def run(op, **params):
    return execute({'operation': op, 'parameters': params}, Path.cwd())
cube = bpy.context.scene.objects['Cube']
cube['b3d_id'] = 'example'
run('material.create', name='Glaze', color='#808080', metallic=.25, coat=.5,
    transmission=.1, ior=1.45, emission='#FFAA00', emission_strength=.2)
run('material.assign', name='example', material='Glaze')
run('light.create', name='Key', type='AREA', location=[3,-2,5], target=[0,0,0], size=4)
run('camera.create', name='Hero', location=[0,0,10], target=[0,0,0], lens=70, aperture=4)
run('world.background', color=[.2,.3,.4])
run('animation.track', name='Cube', frames=[
    {'frame':1, 'location':[1,0,0], 'rotation':[0,0,0]},
    {'frame':5, 'location':[99,0,0]},
    {'frame':9, 'location':[9,0,0], 'rotation':[0,0,1]}])
run('animation.track', name='Cube', replace_location=True, frames=[
    {'frame':1, 'location':[1,0,0]}, {'frame':9,'location':[9,0,0]}])
run('animation.timeline', start=1, end=9, fps=30, frame=3)
target = str(Path('motion.blend').resolve())
bpy.ops.wm.save_as_mainfile(filepath=target)
bpy.ops.wm.open_mainfile(filepath=target, load_ui=False)
scene = bpy.context.scene
obj = scene.objects['Cube']
assert scene.render.fps == 30 and scene.frame_current == 3
assert abs(obj.location.x - 3) < 1e-5 and abs(obj.rotation_euler.z - .25) < 1e-5
assert scene.camera.name == 'Hero' and scene.camera.data.lens == 70
assert scene.camera.data.dof.use_dof and scene.camera.data.dof.focus_distance == 10
assert scene.objects['Key'].data.size == 4
assert obj.active_material.name == 'Glaze'
assert abs(obj.active_material.diffuse_color[0] - .2158605) < 1e-6
assert scene.world.use_nodes
"""
            script = Path(tmp) / "check.py"
            script.write_text(code, encoding="utf-8")
            proc = subprocess.run(
                [engine.probe()["path"], "--background", "--factory-startup",
                 "--disable-autoexec", "--python-exit-code", "1", "--python", str(script)],
                cwd=tmp, env=dict(os.environ, BLENDER_USER_RESOURCES=tmp, TEMP=tmp, TMP=tmp, TMPDIR=tmp),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stdout.decode("utf-8", "replace"))
