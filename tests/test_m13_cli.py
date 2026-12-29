"""僅檢查 M13 CLI 契約。原生情境見 scripts/m13_check.py。"""
import shlex
from copy import deepcopy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from b3d import B3DError, game_commands_m13
from b3d.cli import parse_flags, validate
from b3d.discovery import example


class AnimationCliTests(unittest.TestCase):
    def test_examples(self):
        for key in game_commands_m13.COMMANDS:
            with self.subTest(key=key):
                shown = example(key)
                request = parse_flags(shlex.split(shown["cli"])[1:-1], "example")
                validate(request)
                self.assertEqual(request, shown["request"])

    def test_invalid(self):
        for key, change in [
            ("animation.play", {"action": "jump"}),
            ("animation.inspect", {"tick": -1}),
            ("animation.capture", {"unexpected": None}),
            ("animation.ragdoll", {"entity_ids": []}),
            ("cinematic.control", {"time": -1}),
        ]:
            request = deepcopy(example("game." + key)["request"])
            request["parameters"].update(change)
            with self.subTest(key=key), self.assertRaises(B3DError):
                validate(request)

    @patch("b3d.game.execute_native")
    def test_json_reference(self, native):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "source.json").write_text('{"samples":[]}', encoding="utf-8")
            request = deepcopy(example("game.animation.capture")["request"])
            request["parameters"]["source_ref"] = {"file": "source.json"}
            game_commands_m13.prepare(path, request)
            self.assertEqual(native.call_args.args[1]["parameters"]["source_ref"], {"samples": []})
