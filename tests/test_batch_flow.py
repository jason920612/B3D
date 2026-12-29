"""驗證批次跨步驟相依、候選讀取、資源不足後可恢復。"""
from collections import deque
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import batch, engine, resources, store, tasks


class BatchFlowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.base = store.init(self.root, "batch")["revision"]
        self.pending = deque()
        self.enterContext(patch.object(tasks, "_launch", lambda root, tid: self.pending.append(tid)))
        def build(model, directory):
            self.blend = directory / "source.blend"
            self.preview = directory / "preview.png"
            self.blend.write_bytes(b"blend")
            self.preview.write_bytes(b"preview")
            return {"blend": str(self.blend), "preview": str(self.preview)}

        self.build = self.enterContext(patch.object(engine, "build", side_effect=build))
        self.capture = self.enterContext(patch.object(engine, "capture", side_effect=lambda src, output, *a, **kw: output.write_bytes(b"top")))
        with closing(store.connect(self.root)) as db:
            store.save_plan(db, {"plan_id":"p", "world_id":"test", "world_revision":None,
                                 "base_revision":self.base, "source":{},
                                 "model":{"tiles":[], "summary":{}}})

    def start(self, atomic=True):
        return batch.dispatch(self.root, {
            "operation":"batch.run", "parameters":{"steps":[
                {"id":"build", "operation":"world.build", "targets":["test"],
                 "parameters":{"plan_id":"p"}},
                {"id":"top", "operation":"view.capture", "targets":["test_main"],
                 "parameters":{"angle":"top"}, "after":["build"]}]},
            "options":{"async":True, "atomic":atomic}})["task_id"]

    def finish(self, tid):
        while self.pending:
            tasks.run(self.root, self.pending.popleft())
        return tasks.get(self.root,tid)

    def test_capture_reads_candidate_before_atomic_commit(self):
        tid = self.start()
        self.assertEqual(len(self.pending), 1)
        tasks.run(self.root, self.pending.popleft())
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.head(db),self.base)
        result = self.finish(tid)
        self.assertEqual(result["status"], "succeeded")
        build, capture = result["items"]
        self.assertEqual(capture["revision"], build["revision"])
        self.assertEqual(self.capture.call_args.args[0], self.blend)
        self.assertEqual(capture["angle"],"top")
        self.assertEqual(build["checksums"]["blend"]["size"],5)

    def test_changed_or_missing_staged_file_aborts_publish(self):
        for fault in ("missing", "modified"):
            with self.subTest(fault=fault):
                tid = self.start()
                tasks.run(self.root, self.pending.popleft())
                if fault == "missing":
                    self.preview.unlink()
                else:
                    self.blend.write_bytes(b"BLEND")
                result = self.finish(tid)
                self.assertEqual(result["status"],"failed")
                self.assertEqual(result["items"][0]["error"]["code"],"EXECUTION_FAILED")
                with closing(store.connect(self.root)) as db:
                    self.assertEqual(store.head(db), self.base)

    def test_resource_error_can_be_retried(self):
        def configure(ram):
            resources.dispatch(self.root, {"operation":"resource.configure","parameters":{"ram_mb":ram}})
        configure(1)
        tid = self.start()
        self.assertFalse(self.pending)
        result = self.finish(tid)
        self.assertEqual(result["status"],"failed")
        self.assertEqual(result["items"][0]["error"]["code"], "RESOURCE_EXHAUSTED")
        self.assertEqual(result["items"][1]["error"]["code"], "DEPENDENCY_FAILED")
        configure(1024)
        self.assertEqual(self.finish(tasks.retry(self.root,tid)["task_id"])["status"],"succeeded")

    def test_retry_capture_only(self):
        tid = self.start(False)
        self.capture.side_effect = OSError("capture failed")
        self.assertEqual(self.finish(tid)["status"],"partial")
        self.capture.side_effect = None
        retry = self.finish(tasks.retry(self.root,tid)["task_id"])
        self.assertEqual(retry["status"],"succeeded")
        self.assertEqual(retry["counts"]["discovered"],1)
        self.build.assert_called_once()

    def test_capture_failure_does_not_publish_atomic_world(self):
        self.capture.side_effect = OSError("capture failed")
        result = self.finish(self.start())
        self.assertEqual(result["status"],"failed")
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.head(db),self.base)
