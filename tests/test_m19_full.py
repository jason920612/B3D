import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from b3d import B3DError, m19bench, m19profile, m19validation
from b3d.m19state import digest, file_digest, save


class FullHostTests(unittest.TestCase):
    def setUp(self):
        def manifest(tag):
            files = {"game/src/memory.cpp": tag, "game/tests/memory_test.cpp": "test",
                     "game/trial/memory_probe.cpp": "probe"}
            programs = {k: tag+k for k in ("memory_test", "memory_probe", "executable")}
            return dict(modules=m19profile.DEFAULT, source_files=files, changed_paths=["game/src/memory.cpp"],
                        source_digest=digest(dict(modules=m19profile.DEFAULT, files=files)),
                        artifacts={v: k for k, v in programs.items()}, **programs)

        self.a, self.b = manifest("base"), manifest("candidate")
        self.plan = dict(gates=dict(profile=m19profile.PROFILE, pairs=10), budget=dict(max_cases=76),
                         validation_profile=m19profile.contract(), read_set=self.a["source_files"],
                         affected_tests=["memory_test"], changed_paths=self.b["changed_paths"])

    def test_unknown_evidence_never_dispatches(self):
        self.assertIsNone(m19profile.preflight(self.a, self.b, self.plan))
        for params, reason in [
                (dict(budget=dict(max_cases=75)), "case_budget"),
                (dict(budget=dict(max_cases=76, max_instances=1)), "concurrency_budget"),
                (dict(gates=dict(profile=m19profile.PROFILE, pairs=9)), "insufficient_pairs"),
                (dict(gates=dict(profile=m19profile.PROFILE, waive=True)), "unknown_gates"),
                (dict(validation_profile={}), "profile_changed"),
                (dict(seeds=[7]), "unsupported_impact"),
                (dict(changed_paths=["game/src/other.cpp"]), "unsupported_impact"),
                (dict(read_set={}), "unmeasured_change")]:
            with self.subTest(reason=reason), patch.object(m19validation, "play") as play:
                raw, gates = m19validation._full(None, {}, self.a, self.b, {**self.plan, **params}, None)
                self.assertEqual((gates["verdict"], gates["reason"]), ("inconclusive", reason))
                self.assertFalse(raw["cases"])
                play.assert_not_called()

    def test_probe_must_be_in_manifest(self):
        self.b["memory_probe"] = "different"
        self.assertEqual(m19profile.preflight(self.a, self.b, self.plan), "missing_probes")

    def test_outside_query_needs_other_evidence(self):
        root = Path(__file__).resolve().parents[1]
        original = (root / "game/src/memory.cpp").read_text(encoding="utf8")
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "game/src/memory.cpp"
            source.parent.mkdir(parents=True)
            a, b = dict(source_root=root), dict(source_root=tmp)
            inside = original.replace("auto result = ledger_->totals;", "auto result = ledger_->totals; // inside")
            source.write_text(inside, encoding="utf8")
            self.assertTrue(m19validation._stats_only(a, b))
            source.write_text("// outside\n" + inside, encoding="utf8")
            self.assertFalse(m19validation._stats_only(a, b))

    def test_independent_pairs_and_hard_limits(self):
        def outcome(ns, peak=100, errors=None):
            return dict(p95_ns=ns, peak_bytes=peak, errors=errors or [])

        def judge(values):
            pairs = [dict(baseline=outcome(100), candidate=x) for x in values]
            return m19bench.summarize(dict(pairs=pairs))["verdict"]

        self.assertEqual(judge([outcome(50)]*9), "inconclusive")
        self.assertEqual(judge([outcome(50)]*5+[outcome(110)]*5), "inconclusive")
        self.assertEqual(judge([outcome(95)]*10), "fail")
        self.assertEqual(judge([outcome(50)]*9+[outcome(50, 106)]), "fail")
        self.assertEqual(judge([outcome(50)]*9+[outcome(50, errors=["wrong"])]), "fail")

    def test_missing_raw_and_newer_validation_revoke_adoption(self):
        with TemporaryDirectory() as folder:
            d = Path(folder).resolve()
            evidence = d / "raw.json"
            evidence.write_bytes(b"{}")
            report = dict(eligible=True, build_id="candidate", baseline="baseline",
                          environment=m19validation.environment(), artifacts={str(evidence): file_digest(evidence)})
            save(d, "validation-x", report)
            save(d, "report_digests", {"validation-x": digest(report)})
            save(d, "validations", {"candidate": "validation-x"})
            args = d, "candidate", "validation-x", "baseline"
            self.assertEqual(m19validation.verify_report(*args), report)
            evidence.unlink()
            with self.assertRaises(B3DError) as exc:
                m19validation.verify_report(*args)
            self.assertEqual(exc.exception.details["missing"][0]["path"], str(evidence))
            evidence.write_bytes(b"{}")
            save(d, "validations", {"candidate": "validation-y"})
            with self.assertRaises(B3DError):
                m19validation.verify_report(*args)
