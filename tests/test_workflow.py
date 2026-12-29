"""P10 道路分區與工作流提交前驗證。"""

from contextlib import closing
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, store, tool_registry, tool_runtime, workflow


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "tools" / "road"


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store.init(self.root, "test")
        self.definition = json.loads((EXAMPLE / "workflow.json").read_text("utf8"))
        self.manifest = json.loads((EXAMPLE / "manifest.json").read_text("utf8"))
        tool_registry.register(self.root, self.manifest)
        self.spec = self.manifest["id"] + "@" + self.manifest["version"]
        self.base = tool_registry.install(self.root, self.spec)["revision"]

    def plan(self):
        return workflow.plan(self.root, self.definition, {"width_m": 6})

    def test_repaired_seam_reuses_unaffected_mesh(self):
        east = self.definition["steps"][1]
        east["inputs"]["start_x"] = 11
        with self.assertRaises(B3DError) as caught:
            workflow.run(self.root, self.plan())
        self.assertEqual(caught.exception.details["gap"], 1)
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.head(db), self.base)
        east["inputs"]["start_x"] = 10
        result = workflow.run(self.root, self.plan())
        self.assertEqual(result["cache_hits"], ["west"])
        self.assertEqual(result["seams"][0]["gap"], 0)
        self.assertEqual([m["area"] for m in result["meshes"]], [60, 60])
        self.assertEqual(workflow.run(self.root, self.plan())["cache_hits"], ["west", "east"])

    def test_permissions_checked_before_execution(self):
        with patch.object(tool_runtime, "evaluate") as evaluate:
            self.definition["steps"][1]["permissions"] = ["network"]
            with self.assertRaises(B3DError) as caught:
                self.plan()
            self.assertEqual(caught.exception.code, "PERMISSION_DENIED")
            evaluate.assert_not_called()

    def test_output_binding_and_cycle(self):
        west, east = self.definition["steps"]
        east["inputs"]["length_m"] = {"from": "west.area"}
        self.definition["steps"] = [east, west]
        east.pop("after")
        plan = self.plan()
        self.assertEqual(plan["order"], ["west", "east"])
        self.assertEqual(workflow.run(self.root, plan)["meshes"][1]["area"], 360)
        west["after"] = ["east"]
        with self.assertRaises(B3DError) as caught:
            self.plan()
        self.assertIn("cycle", caught.exception.details)

    def test_inflight_lock_and_mutated_plan(self):
        snap = self.plan()
        self.definition["steps"][0]["name"] = "changed"
        newer = dict(self.manifest, version="1.2.1")
        tool_registry.register(self.root, newer)
        tool_registry.install(self.root, newer["id"] + "@1.2.1")
        self.assertEqual(workflow.run(self.root, snap)["meshes"][0]["name"], "West")
        self.assertEqual(self.plan()["packages"]["west"]["version"], "1.2.1")
        snap["inputs"]["width_m"] = 7
        with self.assertRaises(B3DError):
            workflow.run(self.root, snap)

    def test_bad_inputs_and_missing_dependencies(self):
        with self.assertRaises(B3DError):
            workflow.plan(self.root, self.definition, {"width_m": -1})
        with self.assertRaises(B3DError):
            workflow.plan(self.root, self.definition, {})
        self.definition["steps"][1]["after"] = ["south"]
        with self.assertRaises(B3DError) as caught:
            self.plan()
        self.assertEqual(caught.exception.details["missing"], ["south"])

    def test_dynamic_binding_checks_static_fields_and_types_at_plan_time(self):
        args = self.definition["steps"][1]["inputs"]
        args["segments"] = {"from": "west.area"}
        with self.assertRaises(B3DError):
            self.plan()
        del args["segments"]
        args["length_m"] = {"from": "west.area"}
        args["width_m"] = -2
        with self.assertRaises(B3DError):
            self.plan()
