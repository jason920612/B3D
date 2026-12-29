"""M7 入口、整批傳輸與持久任務。建置完成後另驗證實際原生回覆。"""
import json
from pathlib import Path
import shlex
import tempfile
import time
import unittest
from unittest.mock import patch

from b3d import game, game_commands_m7, game_jobs, store
from b3d.cli import parse_flags, validate
from b3d.discovery import example
from tests.test_cli import invoke


class RenderCliTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name) / "觀測 工作空間"
        self.ws = store.init(self.root, "觀測")
        self.branch = "草案/一"
        self.capture = {
            "protocol": "1.0", "request_id": "one", "operation": "game.render.capture",
            "workspace": str(self.root), "branch": self.branch, "targets": ["A", "B"],
            "parameters": {"width": 8, "height": 8, "planes": ["depth_m", "color"], "views": [
                {"world_id": w, "instance_id": w + "-a", "tick": 0, "camera_id": c}
                for w, c in [("A", "main"), ("B", "ray8"), ("A", "ortho")]]},
            "options": {"idempotency_key": "same"},
        }

    def call(self, *args):
        return invoke(*args, "--workspace", str(self.root), "--branch", self.branch)

    def success(self, *args):
        code, packet = self.call(*args)
        self.assertEqual(code, 0, packet)
        return packet["result"]

    def submit(self):
        return invoke("execute", "--stdin", stdin=json.dumps(self.capture))

    def test_examples(self):
        for name in game_commands_m7.COMMANDS:
            with self.subTest(operation=name):
                shown = example(name)
                req = parse_flags(shlex.split(shown["cli"])[1:-1], "example")
                validate(req)
                self.assertEqual(req, shown["request"])
        self.assertEqual(invoke("help", "game", "render", "window")[1]["result"]["target"]["count"], "0-1")
        self.assertIn("async", invoke("help", "game", "render", "capture")[1]["result"]["options"]["properties"])

    @patch("b3d.game.dispatch")
    def test_reject_before_submit(self, dispatch):
        for args in [
            ("render", "inspect"),
            ("render", "inspect", "--task-id", "a", "--window-id", "b"),
            ("render", "window", "--action", "open", "--window-id", "a"),
            ("render", "window", "--action", "resize", "--window-id", "a", "--width", "0"),
            ("render", "window", "--action", "close", "--window-id", "a", "--height", "1"),
            ("render", "probe", "--backend", "invalid"),
            ("shader", "build", "--source-digest", "builtin"),
        ]:
            self.assertEqual(self.call("game", *args)[0], 2)
        original = self.capture["parameters"]
        for diff in [{"planes": ["unknown"]}, {"views": []}, {"width": True}, {"fail_rebuild": True},
                     {"planes": ["color", "color"]}, {"cancel_indices": [3]}, {"debug": 1},
                     {"views": [{**original["views"][0], "world_id": "C"}]}]:
            self.capture["parameters"] = {**original, **diff}
            self.assertEqual(self.submit()[0], 2)
        dispatch.assert_not_called()

    @patch("b3d.game._require")
    def test_batch_idempotency_and_scope(self, _require):
        def native(args, payload, **kwargs):
            wire = json.loads(payload)
            self.assertEqual(wire["workspace"], self.ws["workspace_id"])
            self.assertEqual(wire["targets"], self.capture["targets"])
            self.assertEqual(wire["parameters"], self.capture["parameters"])
            self.assertEqual(Path(args[1]), game.data_root(self.root, self.branch))
            return 0, {"protocol": "1.0", "request_id": wire["request_id"], "success": True,
                       "result": {"task_id": wire["request_id"], "items": [{"index": i} for i in range(3)]}}

        with patch.object(game, "_invoke", side_effect=native) as host:
            code, first = self.submit()
            self.assertEqual(code, 0, first)
            result = first["result"]
            task = result["task_id"]
            page = self.success("task", "get", task, "--limit", "1")
            self.assertEqual(page["items"], [{"index": 0}])
            self.assertEqual(self.success("task", "get", task, "--cursor", page["next_cursor"])["items"],
                             result["items"][1:])
            self.assertEqual(invoke("task", "get", task, "--workspace", str(self.root))[0], 3)
            self.capture["request_id"] = "other"
            self.assertEqual(self.submit()[1]["result"], result)
            self.capture["options"]["async"] = True
            self.assertEqual(self.submit()[1]["result"]["task_id"], task)
            self.capture["parameters"]["width"] += 1
            self.assertEqual(self.submit()[1]["error"]["code"], "IDEMPOTENCY_CONFLICT")
            host.assert_called_once()

    @patch("b3d.game._require")
    @patch("b3d.game_jobs._launch")
    def test_async_partial(self, launch, _require):
        self.capture["options"]["async"] = True
        task = self.submit()[1]["result"]["task_id"]
        launch.assert_called_once()
        items = [{"index": 0}, {"index": 1, "snapshot_digest": "pinned", "error": {"code": "CANCELLED"}},
                 {"index": 2}]
        packet = {"protocol": "1.0", "request_id": task, "success": False, "error": {
            "code": "PARTIAL", "message": "partial", "details": {"items": items}, "retryable": False}}
        with patch.object(game, "_invoke", return_value=(8, packet)) as host:
            game_jobs.run(self.root, self.branch, task)
            host.assert_called_once()
        self.assertEqual(self.success("task", "get", task)["status"], "partial")
        self.capture["options"].pop("async")
        code, error = self.submit()
        self.assertEqual(code, 8)
        self.assertEqual(error["error"]["details"]["items"], items)
        retry = self.success("task", "retry", task)
        self.assertEqual(retry["retry_of"], task)
        with patch.object(game, "execute", return_value={"items": []}) as execute:
            game_jobs.run(self.root, self.branch, retry["task_id"])
        wire = execute.call_args.args[1]
        self.assertEqual(wire["targets"], ["B"])
        self.assertEqual(wire["parameters"]["views"],
                         [{**self.capture["parameters"]["views"][1], "snapshot_digest": "pinned"}])
        self.assertNotIn("idempotency_key", wire["options"])

    @unittest.skipUnless(game.runtime_binary("game.render.capture").is_file(), "尚未建置 M7")
    def test_native_probe_capture_and_inspect(self):
        code, reply = invoke("game", "render", "probe")
        self.assertEqual(code, 0, reply)
        self.assertIn("adapters", reply["result"])
        rows = self.success("game", "runtime", "create", "A", "B", "--fixture", "counter")["items"]
        for view, row in zip(self.capture["parameters"]["views"], [*rows, rows[0]]):
            view["instance_id"] = row["instance_id"]
        self.capture["options"]["async"] = True
        task = self.submit()[1]["result"]["task_id"]
        deadline = time.monotonic() + 60
        while True:
            job = self.success("task", "get", task)
            if job["status"] not in ("queued", "running"):
                break
            self.assertLess(time.monotonic(), deadline, job)
            time.sleep(.1)
        if not reply["result"]["available"]:
            self.assertEqual(job["error"]["code"], "CAPABILITY_UNAVAILABLE", job)
            return
        self.assertEqual(job["status"], "succeeded", job)
        report = self.success("game", "render", "inspect", "--task-id", task)
        self.assertEqual(report["items"], job["items"])
        self.assertEqual([i["view"] for i in report["items"]], self.capture["parameters"]["views"])
        ids = [row["instance_id"] for row in rows]
        states = self.success("game", "runtime", "inspect", *ids)["items"]
        self.assertEqual([row["tick"] for row in states], [0, 0])
