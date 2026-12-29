"""模擬結果跨用戶端查詢、比較與交付。"""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import B3DError, sim, store


class SimWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.base = store.init(self.root, "simulation")["revision"]

    def call(self, name, options=None, **params):
        return sim.dispatch(self.root, {"operation": "sim." + name,
                                        "parameters": params, "options": options or {}})

    def test_cross_session_resume_and_inspection(self):
        x = self.call("run", config={})
        altered = {"bodies": [{"impulses": [{"frame": 73, "delta_v": [0, 0, 5]}]}]}
        y = self.call("run", config=altered, previous=x["run_id"])
        self.assertEqual(y["reuse"]["Ball"]["resumed_from"], 72)
        self.assertEqual(self.call("inspect", run_id=y["run_id"], frame=72)["samples"],
                         self.call("inspect", run_id=x["run_id"], frame=72)["samples"])
        diff = self.call("compare", left=x["run_id"], right=y["run_id"])
        self.assertEqual(diff["first_difference"], 73)
        self.assertGreater(diff["max_error"], 0)
        page = self.call("list", {"limit": 1})
        z = self.call("run", config=altered)
        self.assertTrue(self.call("compare", left=y["run_id"], right=z["run_id"])["equal"])
        tail = self.call("list", {"limit": 1, "cursor": page["next_cursor"]})
        self.assertEqual(tail["items"], [x])
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.head(db), self.base)

    def test_bake_source_and_tamper_check(self):
        x = self.call("run", config={})
        request = {"operation": "sim.bake", "parameters": {"run_id": x["run_id"]},
                   "targets": ["demo"], "base_revision": self.base}
        with patch("b3d.sim_bake.bake", return_value={}) as bake:
            response = sim.dispatch(self.root, request)
            self.assertEqual(bake.call_args.kwargs["provenance"]["simulation"], response["simulation"])
            self.assertEqual(response["simulation"]["digest"], x["digest"])
            with closing(store.connect(self.root)) as db:
                db.execute("UPDATE sim_runs SET data='{}'")
            with self.assertRaises(B3DError):
                sim.dispatch(self.root, request)
            bake.assert_called_once()

    def test_invalid_input_and_frame_mismatch(self):
        x = self.call("run", config={})
        y = self.call("run", config={"fps": 30})
        for name, params in [
            ("run", {}), ("run", {"file": "example.json", "config": {}}),
            ("inspect", {"run_id": x["run_id"], "frame": 121}),
            ("compare", {"left": x["run_id"], "right": y["run_id"]}),
            ("compare", {"left": x["run_id"], "right": x["run_id"], "tolerance": -1}),
        ]:
            with self.subTest(name=name), self.assertRaises(B3DError) as e:
                self.call(name, **params)
            self.assertEqual(e.exception.code, "INVALID_ARGUMENT")
