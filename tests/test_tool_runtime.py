import copy
import json
import unittest
from pathlib import Path

from b3d import B3DError
from b3d.tool_runtime import evaluate, validate, validate_inputs


ROAD = Path(__file__).resolve().parents[1] / "examples" / "tools" / "road" / "manifest.json"


class ToolRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.manifest = json.loads(ROAD.read_text("utf-8"))
        self.args = self.manifest["examples"][0].copy()

    def reject(self, callback, code="INVALID_ARGUMENT"):
        with self.assertRaises(B3DError) as ctx:
            callback()
        self.assertEqual(ctx.exception.code, code)

    def test_reference_road_and_defaults(self):
        validate(self.manifest)
        short = {"length_m": 10, "width_m": 6}
        self.assertEqual(validate_inputs(self.manifest, short), self.args)
        mesh = evaluate(self.manifest, short)
        self.assertEqual(mesh, evaluate(self.manifest, self.args))
        self.assertEqual(mesh["vertices"][:2], [[0, -3, 0], [0, 3, 0]])
        self.assertEqual(mesh["vertices"][-2:], [[10, -3, 0], [10, 3, 0]])
        self.assertEqual(len(mesh["faces"]), 4)
        self.assertAlmostEqual(mesh["area"], 60, delta=0.001)
        self.assertEqual(mesh, json.loads(json.dumps(mesh, allow_nan=False)))

    def test_authored_geometry(self):
        self.args.update(segments=2, start_x=-4, start_z=3)
        self.manifest["program"]["vertex"][2] = ["+", "start_z", ["floor", ["/", "i", 2]]]
        mesh = evaluate(self.manifest, self.args)
        self.assertEqual(mesh["vertices"][-1], [6, 3, 5])
        self.assertAlmostEqual(mesh["area"], 6 * (10**2 + 2**2)**0.5)

    def test_manifest_contract(self):
        for replacement in [{"runtime": "python-worker"}, {"entrypoint": "arbitrary"},
                            {"examples": [{"length_m": 10, "width_m": 0}]},
                            {"permissions": ["input.read"]}, {"id": "native"}]:
            with self.subTest(replacement=replacement):
                self.reject(lambda: validate({**self.manifest, **replacement}))

    def test_denied_permissions_even_on_direct_execution(self):
        for permission in ("network", "host.write"):
            changed = copy.deepcopy(self.manifest)
            changed["permissions"].append(permission)
            validate(changed)
            self.reject(lambda: evaluate(changed, self.args), "PERMISSION_DENIED")

    def test_reject_bad_inputs(self):
        for extra in [{"width_m": -1}, {"segments": True}, {"length_m": float("nan")},
                      {"start_z": float("inf")}, {"segments": 1.1}, {"start_z": "x"}, {"other": 1}]:
            with self.subTest(extra=extra):
                self.reject(lambda: evaluate(self.manifest, {**self.args, **extra}))

    def test_reject_unknown_operations_and_excessive_work(self):
        self.manifest["program"]["vertex"][0] = ["open", 1]
        self.reject(lambda: validate(self.manifest))
        self.manifest["program"]["vertex"][0] = 0
        self.manifest["program"]["face_count"] = 10**8
        self.reject(lambda: evaluate(self.manifest, self.args), "RESOURCE_EXHAUSTED")
        for _ in range(25):
            self.manifest["program"]["vertex"][0] = ["abs", self.manifest["program"]["vertex"][0]]
        self.reject(lambda: validate(self.manifest), "RESOURCE_EXHAUSTED")

    def test_reject_invalid_mesh_and_arithmetic(self):
        for face in ([0, 1, 100], [0, 0, 1], [0, 1, 2.1], [0, 2, 4], [0, 1, ["/", 1, 0]]):
            self.manifest["program"]["face"] = face
            self.reject(lambda: evaluate(self.manifest, self.args))
