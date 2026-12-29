"""合成封裝、一次性測試金鑰及模擬資格。只在隔離工作空間記錄通道。"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import B3DError, game, m20, m20_stable as stable, store
from scripts.m20_candidate import call
from tests.test_m20_approval import synthetic
from b3d.m20_stable import _qualification as real_qualification


def fixture(index, inputs):
    """Simulate the qualification boundary. This is not an independent machine test."""
    cells = [dict(product=r["product"], platform=r["platform"], artifact_id=r["artifact_id"],
                  verified=True, proof=m20.digest(r)) for r in index["packages"]]
    return dict(schema="b3d.qualification.1", release_id=index["release_id"], index_sha256=m20.digest(index),
                policy_sha256=inputs["policy_sha256"], manifest_sha256=inputs["manifest_sha256"],
                readiness_sha256="a"*64, receipts=cells, qualified=True, blockers=[])


class Stable(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.packages = Path(tmp.name) / "packages"
        src = Path(tmp.name) / "src"
        src.mkdir()
        (src / "synthetic.txt").write_text("synthetic")
        cls.index = dict(targets=["coast"], plan_id="c"*64, worlds=[], packages=[], external_distribution=False)
        for product, platform in m20.MATRIX:
            filename = product + "-" + platform + (".zip" if platform == "windows-x64" else ".tar.gz")
            record = m20.archive.pack(src, cls.packages / filename, product, platform,
                                      dict(plan_id=cls.index["plan_id"], worlds=[], lua=False))
            cls.index["packages"].append(dict(record, filename=filename))

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "workspace"
        store.init(self.root, "合成")
        path, self.wid = game._scope(self.root, "main")
        self.path = path / "release"
        self.controller = dict(schema="b3d.stable.controller.1", bindings=[])
        self.approvals = Path(tmp.name).resolve() / "approvals"
        self.mock_config = self.enterContext(patch.object(stable, "_machine_config", return_value=self.controller))
        self.mock_checks = self.enterContext(patch.object(stable, "_qualification", side_effect=fixture))
        self.rid = self.candidate("a")

    def candidate(self, note):
        data = dict(self.index, notes=note)
        rid = data["release_id"] = m20.digest(data)
        shutil.copytree(self.packages, self.path / rid)
        (self.path / rid / "index.json").write_bytes(m20.encode(data))
        return rid

    def configure(self, *releases):
        trust, pin, self.sign = synthetic(self.approvals.parent)
        for rid in releases or [self.rid]:
            self.controller["bindings"].append(dict(
                workspace_root=str(self.root), workspace_id=self.wid, branch="main", operator=stable._operator(),
                release_id=rid, trust_path=str(trust), trust_sha256=pin, approval_root=str(self.approvals),
                qualification=dict(policy_sha256="1"*64, manifest_sha256="2"*64)))

    def inspect(self):
        return call(self.root, "inspect", dict(release_id=self.rid))

    def params(self, rid=None, generation=0, previous=None):
        return dict(release_id=rid or self.rid, expected_generation=generation, expected_release_id=previous,
                    reason="合成測試", channel="stable")

    def verify(self, params, op="promote", key=None):
        intent = dict(operation=op, **{k: v for k, v in params.items() if k not in ("release_id", "channel")})
        reply = call(self.root, "verify", dict(release_id=params["release_id"], stable_intent=intent), key)
        report = reply["report"]
        self.assertFalse(report["stable"])
        return report["stable_subject"]

    def approve(self, params, op="promote"):
        subject = self.verify(params, op)
        dest = self.approvals / subject["transaction_id"]
        self.sign(subject, dest)
        return dest

    def deny(self, code, fn, *args):
        with self.assertRaises(B3DError) as caught:
            fn(*args)
        self.assertEqual(caught.exception.code, code, caught.exception.details)

    def test_unconfigured_and_request_authority(self):
        params = self.params()
        call(self.root, "verify", dict(release_id=self.rid))
        self.deny("PERMISSION_DENIED", call, self.root, "promote", params)
        self.deny("PERMISSION_DENIED", self.verify, params)
        self.deny("INVALID_ARGUMENT", call, self.root, "promote", dict(params, trust_path="untrusted"))
        for intent, extra in [({"trust_path": "untrusted"}, {}), ({}, {"evidence_dir": "."})]:
            self.deny("INVALID_ARGUMENT", call, self.root, "verify", dict(release_id=self.rid,
                      stable_intent=dict(operation="promote", expected_generation=0,
                                         expected_release_id=None, **intent), **extra))
        self.assertFalse(self.mock_checks.called)
        self.assertFalse(self.inspect()["channels"])
        reply = call(self.root, "promote", dict(params, channel="preview"))
        self.assertEqual(reply["event"]["channel"], "preview")

    def test_operator_and_branch(self):
        self.configure()
        row = self.controller["bindings"][0]
        for key in ("branch", "operator", "workspace_id", "release_id", "workspace_root"):
            old, row[key] = row[key], "mismatch"
            self.deny("PERMISSION_DENIED", self.verify, self.params())
            row[key] = old
        self.assertFalse(self.mock_checks.called)

    def test_real_qualification_rejects_synthetic_inputs(self):
        self.configure()
        self.mock_checks.side_effect = real_qualification
        self.deny("PERMISSION_DENIED", self.verify, self.params())
        self.mock_checks.assert_called_once()
        self.assertFalse(self.inspect()["reports"][-1]["preview"])
        self.assertFalse(self.inspect()["channels"])

    def test_concurrent_generation_replay_and_rollback(self):
        second = self.candidate("b")
        self.configure(self.rid, second)
        params = self.params()
        dest = self.approve(params)

        def submit(key):
            try:
                return key, call(self.root, "promote", params, key)["event"]
            except B3DError as exc:
                return key, exc.code

        with ThreadPoolExecutor(2) as pool:
            outcomes = dict(pool.map(submit, ["same-generation-a", "same-generation-b"]))
        self.assertEqual(list(outcomes.values()).count("REVISION_CONFLICT"), 1, outcomes)
        winner, = [key for key in outcomes if isinstance(outcomes[key], dict)]
        event = outcomes[winner]
        self.assertEqual(event["transaction_id"], dest.name)
        self.assertFalse(event["external_distribution"])
        self.assertEqual(event["generation"], 1)
        state = self.inspect()
        report = state["reports"][-1]
        self.assertTrue(report["stable"])
        self.assertEqual(event["report_digest"], m20.digest(report))
        self.assertEqual(report["approval_receipt"]["transaction_id"], dest.name)
        next_params = self.params(second, 1, self.rid)
        self.deny("INVALID_ARGUMENT", self.verify, next_params, "rollback")
        self.approve(next_params)
        call(self.root, "promote", next_params)
        rollback = self.params(self.rid, 2, second)
        self.approve(rollback, "rollback")
        reply = call(self.root, "rollback", rollback)
        self.assertEqual(reply["event"]["previous"], second)
        self.assertEqual(call(self.root, "promote", params, winner)["event"], event)
        self.deny("REVISION_CONFLICT", call, self.root, "promote", params)
        self.assertEqual([row["generation"] for row in self.inspect()["channels"]], [1, 2, 3])

    def test_failed_reverification_revokes_even_when_bytes_restored(self):
        self.configure()
        params = self.params()
        self.approve(params)
        for name in [self.index["packages"][0]["filename"], "index.json"]:
            target = self.path / self.rid / name
            original = target.read_bytes()
            target.write_bytes(b"broken")
            self.deny("EXECUTION_FAILED", self.verify, params)
            target.write_bytes(original)
            self.assertFalse(self.inspect()["reports"][-1]["preview"])
            self.deny("PERMISSION_DENIED", call, self.root, "promote", params)
            self.verify(params)
        self.assertFalse(self.inspect()["channels"])

    def test_matrix_drift_approval_and_cached_intent(self):
        self.configure()
        params = self.params()
        subject = self.verify(params, "promote", "intent-cache")
        self.sign(subject, self.approvals / subject["transaction_id"])
        self.deny("PERMISSION_DENIED", call, self.root, "promote", dict(params, reason="不同"))
        data = fixture(self.inspect()["index"], self.controller["bindings"][0]["qualification"])
        for overrides in ({"receipts": data["receipts"][:-1]}, {"readiness_sha256": "f"*64},
                          {"qualified": False}, {"policy_sha256": "f"*64}):
            self.mock_checks.side_effect = lambda *args: dict(data, **overrides)
            self.deny("PERMISSION_DENIED", call, self.root, "promote", params)
            self.mock_checks.side_effect = fixture
            self.assertEqual(subject, self.verify(params, "promote", "intent-cache"))
            self.deny("PERMISSION_DENIED", call, self.root, "promote", params)
            self.verify(params)
        (self.approvals / subject["transaction_id"] / "rights.sig").write_bytes(b"broken")
        self.deny("PERMISSION_DENIED", call, self.root, "promote", params)
        self.assertFalse(self.inspect()["channels"])
        self.assertNotIn("stable_subject", self.inspect()["reports"][-1])
