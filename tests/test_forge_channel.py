"""受控二進位內容、真實 SQLite 聚合驗證。"""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, engine, forge_channel as channel, store


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        store.init(self.root, "engines")
        self.base = self.root / "official.exe"
        self.base.write_bytes(b"reference")
        self.candidate = self.root / "candidate.exe"
        self.candidate.write_bytes(b"reference")
        self.boot = self.root / "register.py"
        self.boot.write_bytes(b"bootstrap")
        self.lib = self.root / "component.dll"
        self.lib.write_bytes(b"native")
        self.enterContext(patch.dict(os.environ, B3D_CHANNEL="stable"))
        self.enterContext(patch.object(engine, "probe_path", side_effect=self.probe))
        self.enterContext(engine.workspace(self.root))
        self.official = engine.probe()["build_id"]
        self.c = channel.register(self.root, {
            "path": str(self.candidate), "profile": "extension", "source_digest": "abc",
            "bootstrap": str(self.boot), "files": [str(self.lib)]})["build_id"]

    def probe(self, path=None):
        path = path or self.base
        return dict(available=True, path=str(path), engine_id="official",
                    build_id="sha256:" + engine._digest(path), adapter_id="test")

    def run_command(self, op, **params):
        return channel.dispatch(self.root, dict(operation="engine." + op, parameters=params))

    def test_gate_rejects_late_failure_and_incomplete_test(self):
        self.assertNotEqual(self.official, self.c)
        for suite, passed in [(None, False), ("smoke", True), ("city-node", False)]:
            if suite:
                self.record(suite, passed)
            with self.assertRaises(B3DError):
                self.run_command("promote", build_id=self.c)
            self.assertEqual(engine.probe()["build_id"], self.official)
        self.assertFalse(self.run_command("history")["items"])
        with engine.workspace(self.root, self.c), self.assertRaises(B3DError):
            engine.probe()

    def record(self, suite="city-node", passed=True):
        return channel.record_test(self.root, self.c, dict(
            passed=passed, suite=suite, build_id=self.c))

    def test_promotion_and_rollback_keep_pinned_versions(self):
        old = engine.probe()
        test = self.record()
        self.run_command("promote", build_id=self.c, actor="AI", expected=self.official)
        current = engine.probe()
        self.assertEqual(current["build_id"], self.c)
        self.assertEqual(engine._require(old)["build_id"], self.official)
        self.assertEqual(self.run_command("list")["build_id"], self.c)
        gate = self.run_command("inspect", build_id="stable")["validation"]
        self.assertTrue(gate["passed"])
        self.assertEqual(gate["test_id"], test["test_id"])
        with self.assertRaises(B3DError):
            self.run_command("rollback", expected=self.official)
        reverted = self.run_command("rollback")
        self.assertEqual(engine._require(current)["build_id"], self.c)
        self.assertEqual(engine.probe()["build_id"], self.official)
        history = self.run_command("history")["items"]
        self.assertEqual([e["build_id"] for e in history], [self.official, self.c])
        self.assertEqual(history[1]["actor"], "AI")
        self.assertEqual(history[1]["test_id"], test["test_id"])
        with closing(store.connect(self.root)) as db:
            self.assertEqual(store.head(db), reverted["revision"])

    def test_mutated_file_never_runs_or_falls_back(self):
        self.record()
        self.run_command("promote", build_id=self.c)
        self.lib.write_bytes(b"edited")
        with self.assertRaises(B3DError):
            engine.probe()
        self.run_command("rollback", to="official")
        with self.assertRaises(B3DError):
            self.run_command("promote", build_id=self.c)

    def test_workspace_and_channel_independence(self):
        self.record()
        self.run_command("promote", build_id=self.c, channel="studio")
        self.assertEqual(engine.probe()["build_id"], self.official)
        other = self.root / "other"
        store.init(other, "other")
        with engine.workspace(self.root, "studio"):
            with engine.workspace(self.root):
                self.assertEqual(engine.probe()["build_id"], self.c)
            with engine.workspace(other):
                self.assertEqual(engine.probe()["build_id"], self.official)
        with self.assertRaises(B3DError):
            self.run_command("rollback", channel="other", to=self.c)

    def test_release_and_extension_keep_separate_identities(self):
        released = channel.register(self.root, dict(
            path=str(self.candidate), source_digest="abc", profile="release"))
        self.assertNotIn(released["build_id"], [self.c, self.official])
        channel.record_test(self.root, released["build_id"],
                            dict(build_id=released["build_id"], suite="smoke", passed=True))
        self.run_command("promote", build_id=released["build_id"])
        self.assertEqual(engine.probe()["profile"], "release")

    def test_release_custom_node_cannot_use_a_weaker_gate(self):
        item = channel.register(self.root, dict(
            path=str(self.candidate), source_digest="abc", profile="release",
            required_suite="city-node", files=[str(self.lib)]))
        build_id = item["build_id"]
        for suite, passed in [("city-node", False), ("smoke", True)]:
            channel.record_test(self.root, build_id, dict(
                build_id=build_id, suite=suite, passed=passed))
        with self.assertRaises(B3DError):
            self.run_command("promote", build_id=build_id)
        channel.record_test(self.root, build_id, dict(
            build_id=build_id, suite="city-node", passed=True))
        self.lib.write_bytes(b"modified")
        with self.assertRaises(B3DError):
            self.run_command("promote", build_id=build_id)
