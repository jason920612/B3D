"""M4 引擎工作指令與核心入口的合約檢查。"""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import engine
from b3d.discovery import describe
from tests.test_cli import invoke


class ForgeCliTests(unittest.TestCase):
    def test_road_availability_and_pinned_scene(self):
        def roads(*args):
            code, packet = invoke("capabilities", *args)
            self.assertEqual(code, 0, packet)
            return {op["operation"]: op for op in packet["result"]["operations"]
                    if op["operation"].endswith(".road")}

        with patch("b3d.engine.probe", return_value={"available": True, "engine_id": "official"}):
            default = roads()
            self.assertFalse(default["mesh.road"]["available"])
            self.assertFalse(default["geometry.road"]["available"])
            scene = {"scene_id": "Pinned", "scene_revision": "rev", "source": {"engine": {"build_id": "old"}}}
            with patch("b3d.studio.inspect", return_value=scene), patch("b3d.forge_channel.resolve") as resolve:
                resolve.return_value = {"available": True, "profile": "extension", "build_id": "old"}
                pinned = roads("--scene", "Pinned")
                self.assertEqual(resolve.call_args.args[1], "old")
                self.assertTrue(pinned["mesh.road"]["available"])
                self.assertFalse(pinned["geometry.road"]["available"])
                check = pinned["mesh.road"]["check"]
                self.assertEqual(check["operation"], "api.coverage")
                self.assertEqual(check["targets"], ["Pinned"])
                with patch("b3d.native.dispatch", return_value={}) as native:
                    self.assertEqual(invoke("api", "coverage", "--scene", "Pinned", "--query", "mesh.b3d_road")[0], 0)
                    self.assertEqual(native.call_args.args[1]["targets"], ["Pinned"])
                resolve.return_value = {"available": True, "profile": "release", "required_suite": "smoke"}
                self.assertFalse(roads("--engine", "plain")["geometry.road"]["available"])
                resolve.return_value["required_suite"] = "city-node"
                core = roads("--engine", "road")
                self.assertTrue(core["geometry.road"]["available"])
                self.assertFalse(core["mesh.road"]["available"])
        self.assertEqual(invoke("capabilities", "--scene", "Pinned", "--engine", "official")[0], 2)

    def test_source_actions(self):
        with patch("b3d.forge_source.dispatch", return_value={}) as dispatch:
            for args, expected in (
                (["fork", "--from", "official", "--name", "dev", "--path", "source tree"],
                 {"from": "official", "name": "dev", "path": "source tree"}),
                (["source", "--engine", "dev", "--apply", "新功能.patch", "--base", "hash"],
                 {"engine": "dev", "apply": "新功能.patch", "base": "hash"}),
                (["source", "--engine", "dev", "--diff"], {"engine": "dev", "diff": True}),
            ):
                code, response = invoke("engine", *args)
                self.assertEqual(code, 0, response)
                self.assertEqual(dispatch.call_args.args[1]["parameters"], expected)

    def test_async_submission_and_job_routing(self):
        with patch("b3d.forge_jobs.dispatch", return_value={"status": "queued"}) as dispatch:
            for args, expected in (
                (["build", "dev", "--profile", "extension", "--jobs", "3"],
                 {"name": "dev", "profile": "extension", "jobs": 3}),
                (["test", "candidate", "--suite", "city-node"], {"build_id": "candidate", "suite": "city-node"}),
                (["compare", "--engines", "official,candidate", "--scene", "Studio"],
                 {"engines": "official,candidate", "scene": "Studio"}),
                (["compare", "--engines", '["official","candidate"]'],
                 {"engines": ["official", "candidate"]}),
            ):
                code, response = invoke("engine", *args, "--async", "--idempotency-key", "ticket")
                self.assertEqual(code, 0, response)
                request = dispatch.call_args.args[1]
                self.assertEqual(request["parameters"], expected)
                self.assertEqual(request["options"], {"async": True, "idempotency_key": "ticket"})
                self.assertEqual(invoke("execute", "--stdin", stdin=json.dumps(request))[0], 0)
                self.assertEqual(dispatch.call_args.args[1], request)
            self.assertEqual(invoke("engine", "jobs", "--limit", "20", "--cursor", "next")[0], 0)
            self.assertEqual(dispatch.call_args.args[1]["options"], {"limit": 20, "cursor": "next"})
            for action in ("get", "cancel", "retry"):
                self.assertEqual(invoke("task", action, "forge_123")[0], 0)
                self.assertEqual(dispatch.call_args.args[1]["operation"], "task." + action)
            with patch("b3d.tasks.get", return_value={}) as regular:
                self.assertEqual(invoke("task", "get", "task_123")[0], 0)
                regular.assert_called_once()

    @patch("b3d.core.dispatch")
    def test_reject_before_submission(self, dispatch):
        for args in (
            "engine source --engine official --apply p.patch --base abc",
            "engine source --apply p.patch --base abc",
            "engine source --engine dev --apply p.patch",
            "engine source --engine dev --diff --read f.cc",
            "engine build dev --jobs 0", "engine build dev --profile unknown",
            "engine test candidate --suite missing", "engine build dev --atomic",
            "engine promote candidate --async", "engine jobs --limit 0",
        ):
            code, packet = invoke(*args.split())
            self.assertEqual(code, 2, packet)
        dispatch.assert_not_called()
        self.assertEqual(describe("engine.build")["options"]["properties"]["async"], {"type": "boolean"})

    def test_channel_actions_and_context(self):
        with TemporaryDirectory() as folder, patch.dict(os.environ, {"B3D_CHANNEL": "preview"}):
            root = Path(folder).resolve()
            def check_scope(path, request):
                self.assertEqual(path, root)
                self.assertEqual(engine._SCOPE.get(), (path, "preview"))
                return request["parameters"]

            with patch("b3d.forge_channel.dispatch", side_effect=check_scope):
                for args, expected in (
                    ("list", {}), ("inspect official", {"build_id": "official"}),
                    ("promote candidate --channel preview --expected v0 --actor ai",
                     {"build_id": "candidate", "channel": "preview", "expected": "v0", "actor": "ai"}),
                    ("rollback --channel preview --to official", {"channel": "preview", "to": "official"}),
                    ("history --channel preview", {"channel": "preview"}),
                ):
                    code, response = invoke("engine", *args.split(), "--workspace", folder)
                    self.assertEqual(code, 0, response)
                    self.assertEqual(response["result"], expected)
                    self.assertIsNone(engine._SCOPE.get())
            with patch("b3d.forge_channel.resolve", return_value={"available": True}) as resolve:
                self.assertEqual(invoke("capabilities", "--engine", "official", "--workspace", folder)[0], 0)
                resolve.assert_called_once_with(root, "official")
