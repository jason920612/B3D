"""多世界編譯，公開 CLI、持久任務、來源與並行上限。"""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import threading
import time
import tracemalloc
import unittest
from unittest.mock import patch
from uuid import uuid4

from b3d import B3DError, cli, game, m8_assets, m8_store, store
from b3d.m8_exchange import export_asset
from test_m8_exchange import ruler


ROOT = Path(__file__).resolve().parents[1]


class BatchCompile(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        store.init(self.root, "batch")
        self.folder = game.data_root(self.root, "main") / "assets"
        self.sources = {}
        for name, width in (("dock", 2), ("tower", 5)):
            scene = ruler()
            scene["meshes"]["ruler"]["positions"][1][0] = width
            path = self.root / (name + ".gltf")
            export_asset(scene, path, {})
            req = self.request([name], path=path.name, format="gltf")
            req["operation"] = "game.asset.import"
            cli.validate(req)
            item = game.dispatch(self.root, req)["items"][0]
            self.sources[name] = [dict(asset_id=name, revision=item["revision"])]

    def request(self, targets, **params):
        return dict(protocol="1.0", request_id=uuid4().hex, operation="game.asset.compile",
                    targets=targets, parameters=params, options=dict(idempotency_key=uuid4().hex))

    def call(self, *args, error=None):
        run = subprocess.run([sys.executable, "-B", "-m", "b3d", *args, "--workspace", self.root, "--json"],
                             cwd=ROOT, capture_output=True, timeout=60)
        data = json.loads(run.stdout)
        if error:
            self.assertEqual(data["error"]["code"], error, data)
            return data["error"]["details"]
        self.assertTrue(data["success"], data)
        return data["result"]

    def test_cli_partial_and_stable_pages(self):
        schema = self.call("schema", "game", "asset", "compile")["parameters"]
        self.assertEqual(schema["oneOf"], [{"required": ["sources"]}, {"required": ["sources_by_world"]}])
        self.assertEqual(schema["properties"]["workers"]["maximum"], 64)
        sources = {"west": self.sources["tower"], "east": self.sources["dock"],
                   "lost": [dict(asset_id="dock", revision="0"*64)]}
        args = ("game", "asset", "compile", "--target", "east", "--target", "lost", "--target", "west",
                "--sources-by-world", json.dumps(sources), "--workers", "2", "--idempotency-key", "maps")
        details = self.call(*args, error="PARTIAL")
        self.assertEqual(details["metrics"], dict(workers=2, succeeded=2, failed=1))
        self.assertEqual([i["target"] for i in details["items"]], ["east", "lost", "west"])
        self.assertEqual(details["items"][1]["error"]["code"], "MISSING_DEPENDENCY")
        for i in (0, 2):
            item = details["items"][i]
            manifest = m8_store.manifest(self.folder, item["manifest_digest"])
            self.assertEqual(manifest["sources"], sources[item["target"]])
        self.assertEqual(details, self.call(*args, error="PARTIAL"))
        page = self.call("task", "get", details["task_id"], "--limit", "1")
        self.assertEqual(page["status"], "partial")
        self.assertEqual(page["items"], details["items"][:1])
        last = self.call("task", "get", details["task_id"], "--cursor", page["next_cursor"])
        self.assertEqual(last["items"], details["items"][1:])
        self.assertIsNone(last["next_cursor"])

    def test_validation_and_legacy(self):
        refs = self.sources["tower"]
        for params in ({}, dict(sources=refs, sources_by_world=self.sources),
                       dict(sources_by_world={"dock": refs}), dict(sources_by_world={**self.sources, "extra": refs}),
                       dict(sources_by_world={**self.sources, "tower": []}),
                       dict(sources_by_world={"dock": refs, "tower": [{"asset_id":"tower"}]}),
                       dict(sources=refs, workers=0), dict(sources=refs, workers=65)):
            with self.assertRaises(B3DError):
                cli.validate(self.request(["dock", "tower"], **params))
        old = self.request(["dock", "tower"], sources=refs)
        cli.validate(old)
        result = game.dispatch(self.root, old)
        self.assertNotIn("metrics", result)
        new = self.request(old["targets"], sources_by_world=dict.fromkeys(old["targets"], refs), workers=2)
        self.assertEqual([i["manifest_digest"] for i in result["items"]],
                         [i["manifest_digest"] for i in game.dispatch(self.root, new)["items"]])
        output = self.root / "package"
        bad = self.request(["dock", "tower"], sources_by_world=self.sources, workers=2,
                           package_path=str(output), release=True)
        with self.assertRaises(B3DError) as caught:
            game.dispatch(self.root, bad)
        self.assertEqual(caught.exception.code, "INVALID_ARGUMENT")
        self.assertEqual(len(caught.exception.details["items"]), 2)
        self.assertFalse(output.exists())

    def test_many_targets_do_not_increase_the_worker_limit(self):
        targets = [f"estimate-{index}" for index in range(97)]
        rows = {key: self.sources["dock" if i%2 else "tower"] for i, key in enumerate(targets)}
        request = self.request(targets, sources_by_world=rows, workers=3, estimate=True)
        request["options"]["async"] = True
        cli.validate(request)
        receipt = game.dispatch(self.root, request)
        result = receipt
        deadline = time.monotonic()+30
        while result["status"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(.05)
            result = self.call("task", "get", receipt["task_id"], "--limit", "10")
        self.assertEqual(result["status"], "succeeded")
        self.assertEqual(result["result"]["metrics"], dict(workers=3, succeeded=97, failed=0))
        self.assertEqual([r["target"] for r in result["items"]], targets[:10])
        self.assertIsNotNone(result["next_cursor"])
        self.assertFalse((self.folder / "worlds").exists())

    def test_cancellation_retry_prunes_only_committed_worlds(self):
        request = self.request(["dock", "tower"], sources_by_world=self.sources, workers=1)
        original = m8_assets.one

        def cancel(root, folder, req, target):
            result = original(root, folder, req, target)
            if target == "dock":
                (folder.parent / (req["request_id"] + ".cancel")).touch()
            return result

        with patch.object(m8_assets, "one", cancel), self.assertRaises(B3DError) as caught:
            game.dispatch(self.root, request)
        self.assertEqual(caught.exception.code, "PARTIAL")
        task = caught.exception.details["task_id"]
        retry = self.call("task", "retry", task)
        self.assertEqual(retry["retry_of"], task)
        deadline = time.monotonic()+30
        while retry["status"] in ("queued", "running") and time.monotonic() < deadline:
            time.sleep(.05)
            retry = self.call("task", "get", retry["task_id"])
        self.assertEqual(retry["status"], "succeeded", retry)
        self.assertEqual([i["target"] for i in retry["items"]], ["tower"])
        manifest = m8_store.manifest(self.folder, retry["items"][0]["manifest_digest"])
        self.assertEqual(manifest["sources"], self.sources["tower"])

    def test_bounded_shared_cache_and_estimates(self):
        before = tracemalloc.is_tracing()
        barrier = threading.Barrier(2, timeout=10)
        threads = set()
        original = m8_assets.compile_assets

        def paired(*args):
            threads.add(threading.get_ident())
            barrier.wait()
            return original(*args)

        targets = [f"world-{index}" for index in range(12)]
        req = self.request(targets, workers=2, sources=self.sources["dock"])
        with patch.object(m8_assets, "compile_assets", paired):
            result = game.dispatch(self.root, req)
        self.assertEqual(len(threads), 2)
        self.assertEqual([i["target"] for i in result["items"]], targets)
        self.assertTrue(all(i["peak_python_bytes"] > 0 for i in result["items"]))
        self.assertEqual(tracemalloc.is_tracing(), before)
        estimates = self.request(["tower", "dock"], workers=2, sources_by_world=self.sources, estimate=True)
        rows = game.dispatch(self.root, estimates)["items"]
        for row in rows:
            self.assertFalse(row["published"])
            self.assertFalse((self.folder / "manifests" / row["manifest_digest"]).exists())
