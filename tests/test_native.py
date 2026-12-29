"""單步、場景批次與原生探測都應使用相同的操作範圍。"""
from pathlib import Path
import unittest
from unittest.mock import patch

from b3d import B3DError, m3cli, native, native_ops


class NativeDispatchTests(unittest.TestCase):
    def test_registry_and_read_only_classification(self):
        self.assertEqual(set(native.COMMANDS), set(native_ops._HANDLERS))
        self.assertEqual(set(native.READ_ONLY), {"api.get", "api.coverage", "api.describe",
                                                  "select.faces", "spatial.distance", "render.image",
                                                  "render.animation", "export.scene"})
        for op, spec in native.COMMANDS.items():
            self.assertEqual(spec, m3cli.COMMANDS[op])
            native.validate_step({"operation": op, "parameters": spec["params"]})

    def test_rejects_unregistered_steps_before_loading_blender(self):
        for op, params in (("does.not.exist", {}), ("mesh.cube", {}),
                           ("mesh.cube", {"name": "Cube", "unexpected": 1}),
                           ("export.scene", {"path": "existing/model.obj"})):
            with self.subTest(op=op), self.assertRaises(B3DError) as error:
                native_ops.execute({"operation": op, "parameters": params}, Path("."))
            self.assertEqual(error.exception.code, "INVALID_ARGUMENT")

    def test_nested_targets_are_resolved_or_rejected(self):
        move = {"operation": "spatial.place", "parameters": {"on": "Table"}, "targets": ["Vase"]}
        self.assertEqual(native.validate_step(move)["parameters"]["name"], "Vase")
        for invalid in ({"targets": ["Vase", "Plate"]}, {"operation": "mesh.cube"},
                        {"parameters": {"name": "Plate", "on": "Table"}}):
            with self.assertRaises(B3DError):
                native.validate_step({**move, **invalid})

    @patch("b3d.studio.apply")
    def test_capture_alias_and_snapshot(self, apply):
        apply.return_value = {"revision": "v1", "results": [{"path": "frame.png", "angle": "top"}]}
        request = {"operation": "view.capture", "targets": ["Studio"], "base_revision": "v1",
                   "parameters": {"angle": "top"}}
        out = native.dispatch(Path("."), request)
        self.assertEqual(out["path"], "frame.png")
        self.assertEqual(out["revision"], "v1")
        self.assertEqual(apply.call_args.args[2][0]["operation"], "render.image")
        self.assertEqual(apply.call_args.kwargs["base_revision"], "v1")
        with self.assertRaises(B3DError):
            native.dispatch(Path("."), {**request, "targets": ["Studio", "Other"]})
        self.assertEqual(apply.call_count, 1)
