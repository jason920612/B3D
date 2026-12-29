from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
import json
import os

from b3d import B3DError, engine, forge_channel, forge_test, store, studio


class EngineValidation(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        store.init(self.root, "validation")
        self.info = dict(build_id="sha256:candidate", profile="extension",
                         available=True, version="4.5.18")
        self.req = {"operation": "engine.test", "parameters": {"build_id": "stable"}}

    def test_gate_sticks_to_resolved_id_and_required_suite(self):
        for profile in ("extension", "release"):
            info = dict(self.info, profile=profile, required_suite="city-node")
            with patch.object(forge_channel, "resolve", return_value=info):
                frozen = forge_test.freeze(self.root, self.req)
            self.assertEqual(frozen["parameters"]["suite"], "city-node")
            self.assertEqual(frozen["_test_lock"]["build_ids"], [info["build_id"]])
            self.assertNotIn("suite", self.req["parameters"])

    def test_failed_build_is_recorded_as_failed(self):
        with patch.object(forge_channel, "resolve", return_value=self.info), \
                patch.object(forge_test, "_test", side_effect=B3DError("EXECUTION_FAILED", "道路面積錯誤")), \
                patch.object(forge_channel, "record_test", return_value={"test_id": "t"}) as record:
            with self.assertRaises(B3DError) as err:
                forge_test.dispatch(self.root, self.req)
        report = json.loads(Path(err.exception.details["report"]).read_text(encoding="utf-8"))
        self.assertEqual(report["error"]["message"], "道路面積錯誤")
        self.assertFalse(report["passed"])
        self.assertFalse(record.call_args.args[2]["passed"])

    def test_cancelled_does_not_grant_permission(self):
        with patch.object(forge_channel, "resolve", return_value=self.info), \
                patch.object(forge_test, "_test", return_value={}), \
                patch("b3d.forge_jobs.before_publish", side_effect=B3DError("CANCELLED", "取消")), \
                patch.object(forge_channel, "record_test") as record:
            with self.assertRaises(B3DError) as err:
                forge_test.dispatch(self.root, dict(self.req, task_id="forge_test"))
            self.assertEqual(err.exception.code, "CANCELLED")
            record.assert_not_called()

    def test_compare_refuses_changed_input_before_execution(self):
        src = self.root / ".b3d" / "scene.blend"
        src.write_bytes(b"before")
        scene = {"artifacts": {"blend": str(src)}, "scene_id": "A", "revision": "r1"}
        req = {"operation": "engine.compare", "parameters": {"engines": "a,b", "scene": "A"}}
        with patch.object(forge_channel, "resolve", return_value=self.info), \
                patch.object(studio, "inspect", return_value=scene), \
                patch.object(forge_test, "_run") as run:
            frozen = forge_test.freeze(self.root, req)
            src.write_bytes(b"edited")
            with self.assertRaises(B3DError) as err:
                forge_test.dispatch(self.root, frozen)
            self.assertEqual(err.exception.code, "REVISION_CONFLICT")
            run.assert_not_called()

    @skipUnless(os.environ.get("B3D_TEST_BLENDER") == "1", "需真實 Blender")
    def test_official_reopen_and_compare_pinned_scene(self):
        first = forge_test.dispatch(self.root, {"operation": "engine.test",
                                                "parameters": {"build_id": "official"}})
        self.assertTrue(first["passed"])
        self.assertEqual(first["cube"]["area"], 24.0)
        self.assertEqual(first["sha256"], engine._digest(Path(first["blend"])))
        scene = studio.create(self.root, "Bench", steps=[{"operation": "mesh.cube",
                                     "parameters": {"name": "TestBlock", "size": 3}}])
        frozen = forge_test.freeze(self.root, {"operation": "engine.compare",
                        "parameters": {"engines": ["official", "stable"], "scene": "Bench"}})
        result = forge_test.dispatch(self.root, frozen)
        self.assertTrue(result["equivalent"])
        self.assertEqual(result["engines"][0]["metrics"]["vertices"], 8)
        self.assertEqual(result["scene"]["revision"], scene["scene_revision"])
        self.assertEqual(result["sha256"], scene["sha256"])
