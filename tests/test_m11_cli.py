"""核對 M11 CLI 探索結果與原生請求形狀。"""
import json
import os
from pathlib import Path
import shlex
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, game_commands_m11
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from tests.test_cli import invoke


class LightingCliTests(unittest.TestCase):
    def test_examples(self):
        for name in game_commands_m11.COMMANDS:
            with self.subTest(operation=name):
                shown = example(name)
                request = parse_flags(shlex.split(shown["cli"])[1:-1], "example")
                validate(request)
                self.assertEqual(request, shown["request"])
                request["parameters"]["unknown"] = 3
                with self.assertRaises(B3DError):
                    validate(request)

    def test_lit_capture(self):
        req = example("game.render.capture")["request"]
        req["parameters"].update(shading="lit", lighting={"exposure_ev": 1},
                                 planes=["scene_linear_f32", "color", "motion_px", "motion_valid", "sky"])
        validate(req)
        req = example("game.render.inspect")["request"]
        req["parameters"] = {"task_id": "game_demo", "pixel": [32, 18], "view_index": 0}
        validate(req)

    @unittest.skipUnless(os.environ.get("B3D_M11_BINARY"), "需指定含 M11 的原生執行檔")
    def test_cli_world_isolation(self):
        from b3d import game, store
        exe = Path(os.environ["B3D_M11_BINARY"]).resolve(strict=True)
        with tempfile.TemporaryDirectory() as folder, patch.dict(game._HOSTS, game=exe), patch.object(game, "BINARY", exe):
            workspace = Path(folder) / "coast"
            store.init(workspace, "coast")

            def cli(*args):
                code, packet = invoke("game", *args, "--workspace", str(workspace))
                self.assertEqual(code, 0, packet)
                return packet["result"]

            def world(name):
                obj = cli("runtime", "create", name, "--fixture", "counter", "--seed", "7")
                return dict(world_id=name, instance_id=obj["items"][0]["instance_id"], camera_id="main", tick=0)

            dawn, night = world("dawn"), world("night")
            graph = {"rail": {"nodes": [
                {"id": "wet", "op": "parameter", "type": "scalar", "value": .6},
                {"id": "out", "op": "surface", "roughness": "wet"}]}}

            def compile_rail(roughness):
                return cli("material", "compile", "--material-ids", '["rail"]', "--profiles", '["G1"]',
                           "--materials", json.dumps(graph), "--overrides", json.dumps({"rail": {"wet": roughness}}))

            dry, wet = compile_rail(.65), compile_rail(.2)
            self.assertNotEqual(dry["candidate"], wet["candidate"])
            self.assertTrue(wet["materials"][0]["cache_hit"])

            def shoot(view, material, lx, power):
                lights = [dict(id="sun", kind="directional", direction=[.3, .5, -1], unit="lx", intensity=lx),
                          dict(id="beacon", kind="spot", position=[0, 0, 9], direction=[0, 0, -1],
                               unit="cd", intensity=power)]
                options = dict(candidate=material["candidate"], lights=lights, bindings={"tower": "rail"})
                shot = cli("render", "capture", view["world_id"], "--views", json.dumps([view]),
                           "--width", "64", "--height", "36", "--planes", '["scene_linear","color"]',
                           "--shading", "lit", "--lighting", json.dumps(options))
                pixel = cli("render", "inspect", "--task-id", shot["task_id"], "--pixel", "[32,18]")
                self.assertEqual(pixel["view"]["world_id"], view["world_id"])
                return shot["items"][0]["planes"]["scene_linear"]["digest"]

            before = shoot(dawn, dry, 4, 0)
            powered = shoot(night, wet, .05, 100)
            self.assertNotEqual(powered, shoot(night, wet, .05, 0))
            self.assertNotEqual(powered, shoot(night, dry, .05, 100))
            self.assertEqual(powered, shoot(night, wet, .05, 100))
            self.assertEqual(before, shoot(dawn, dry, 4, 0))
