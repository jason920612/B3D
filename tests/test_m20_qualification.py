"""Qualification is recomputed from local packages and field receipts, never a saved verdict."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b3d import m20
from scripts import m20_qualification as q
from scripts import m20_independent as field


ROOT = Path(__file__).resolve().parents[1]
QA = ROOT/".runtime/m20/headland"
DOC = ROOT/"docs/game"


def headland_inputs():
    return dict(source=str(QA), manifest=str(DOC/"M20_HEADLAND.json"),
                manifest_sha256="870ed54fff31b757278d792ed52e11ee74002c94a1f662c24cae5b5806c35977",
                inventories={platform: dict(path=str(DOC/"M20_MACHINE_HEADLAND"/(platform+".json")), sha256=pin)
                             for platform, pin in (
                                 ("windows-x64", "534c62fee88ffde9f1af39cddedbfe9c90fb648a24e748392e33127d72c024fd"),
                                 ("linux-x64", "2889f850187c11c1156f71cf5f33edee6720f16448b97b6e6bee06bf3d85b269"))},
                editor_gpu=dict(path=str(QA/"lamp-gpu"),
                                sha256="1560519a6abc556718b76d5448231b2e43c423924112aae9d1fa12d0d60735e7"))


class InputBoundary(unittest.TestCase):
    def test_saved_verdict_and_unknown_fields_are_not_inputs(self):
        record = json.loads((DOC/"M20_HEADLAND_READINESS.json").read_bytes())
        record.update(clean_host_verified=True, qualified=True)
        with self.assertRaisesRegex(ValueError, "qualification_inputs"):
            q.verify({}, record)
        with self.assertRaisesRegex(ValueError, "qualification_inputs"):
            q._inputs(dict(headland_inputs(), readiness=record))

    def test_incomplete_ledger_and_platforms_fail(self):
        with self.assertRaisesRegex(ValueError, "qualification_controller"):
            q._inputs(dict(headland_inputs(), policy="test"))
        with self.assertRaisesRegex(ValueError, "qualification_platforms"):
            q._inputs(dict(headland_inputs(), inventories={}))
        with self.assertRaisesRegex(ValueError, "qualification_path"):
            q._path("relative/example")
        with self.assertRaisesRegex(ValueError, "qualification_duplicate"):
            q._parse(b'{"policy":"one","policy":"two"}')

    @unittest.skipUnless((QA/"lamp-gpu/report.json").is_file(), "Requires archived Headland QA")
    def test_headland_originals_match_local_report_but_are_not_qualified(self):
        index = json.loads((QA/"packages/index.json").read_bytes())
        inputs = headland_inputs()
        report = json.loads((DOC/"M20_HEADLAND_READINESS.json").read_bytes())
        result = q.verify(index, inputs)
        self.assertEqual(result["readiness_sha256"], m20.digest(report))
        self.assertFalse(result["qualified"])
        self.assertEqual(len(result["receipts"]), 8)
        self.assertFalse(any(r["verified"] or r["routes"] for r in result["receipts"]))
        self.assertIn("field_hardware_incomplete", result["blockers"])
        self.assertIn("field_controller_missing", result["blockers"])
        with self.assertRaisesRegex(ValueError, "qualification_invalid"):
            q.verify(dict(index, release_id="0"*64), inputs)
        with self.assertRaisesRegex(ValueError, "qualification_invalid"):
            q.verify(index, dict(inputs, manifest_sha256="1"*64))

    @unittest.skipUnless((QA/"lamp-gpu/report.json").is_file(), "Requires archived Headland QA")
    def test_enrollment_without_field_runs_does_not_promote_local_routes(self):
        index = json.loads((QA/"packages/index.json").read_bytes())
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            data = headland_inputs()
            excluded = [field.enrollment(Path(d["path"]), d["sha256"])["identity_sha256"]
                        for d in data["inventories"].values()]
            # No signatures and no returned observations. Only a synthetic pending request.
            policy = dict(schema="b3d.field-policy.1", excluded_identities=excluded, reviewer_public_key="1"*64,
                          machines={"fixture":dict(platform="linux-x64", identity_sha256="2"*64,
                                                   runner_public_key="3"*64)})
            policy_path = base/"policy.json"
            policy_path.write_bytes(m20.encode(policy))
            ledger = base/"test-store"
            field.issue(ledger, policy, m20.digest(policy), index, m20.digest(index), "fixture", "editor", 1)
            data.update(store=str(ledger), policy=str(policy_path), policy_sha256=m20.digest(policy))
            result = q.verify(index, data)
            self.assertEqual(result["policy_sha256"], m20.digest(policy))
            self.assertFalse(result["qualified"])
            self.assertIn("field_missing:linux-x64/editor", result["blockers"])
            self.assertFalse(any(r["verified"] or r["routes"] for r in result["receipts"]))


class RollupOnly(unittest.TestCase):
    """Synthetic reducer tests. They cannot generate a controller-approved field report."""
    def setUp(self):
        self.options = dict(pin="f"*64, independent=("store", "policy", "e"*64))
        self.index = dict(release_id="d"*64, packages=[])
        items = []
        for platform, product in q.CELLS:
            row = dict(platform=platform, product=product, artifact_id=m20.digest([platform, product]))
            self.index["packages"].append(row)
            routes = {}
            if product in ("editor", "player"):
                routes = {name:dict(api="D3D12" if name == "d3d12" else "1.3.1", device="fixture", hardware=True)
                          for name in q.GRAPHICS[platform]}
            signatures = {k:m20.digest([k, platform, product])
                          for k in ("challenge", "proof", "run_sha256", "review_sha256")}
            items.append(dict(row, local_evidence="local", independent_machine="verified", independent_issues=[],
                              independent_receipt=dict(row, routes=routes, **signatures)))
        self.report = dict(index_sha256=m20.digest(self.index), release_id=self.index["release_id"],
                           manifest_sha256=self.options["pin"], field_policy_sha256="e"*64,
                           checks=dict(local_workflows_complete=True, pinned_evidence_complete=True,
                                       inventory_valid=True, required_cells=8, local_cells=8,
                                       independent_cells=8, independent_invalid=0),
                           items=items, issues=[], clean_host_verified=True)

    def result(self):
        return q._summarize(self.index, self.options, self.report)

    def test_complete_distinct_receipts_and_missing_cell(self):
        result = self.result()
        self.assertTrue(result["qualified"])
        self.assertEqual(sum(len(r["routes"]) for r in result["receipts"]), 6)
        self.assertEqual(m20.digest(result), m20.digest(self.result()))
        self.report["items"][0]["independent_machine"] = "unverified"
        self.assertFalse(self.result()["qualified"])
        self.assertIn("field_hardware_incomplete", self.result()["blockers"])

    def test_software_route_cannot_be_overridden_by_local_gpu(self):
        item = self.report["items"][0]
        item["graphics"] = {"vulkan": {"kind":"hardware"}}
        item["independent_receipt"]["routes"]["vulkan"]["device"] = "llvmpipe LLVM 21"
        with self.assertRaisesRegex(ValueError, "qualification_software_route"):
            self.result()
        item["independent_receipt"]["routes"].clear()
        with self.assertRaisesRegex(ValueError, "qualification_field_routes"):
            self.result()

    def test_receipt_rebinding_and_repeated_proof(self):
        first = self.report["items"][0]["independent_receipt"]
        second = self.report["items"][1]["independent_receipt"]
        second["proof"] = first["proof"]
        with self.assertRaisesRegex(ValueError, "qualification_receipt_replay"):
            self.result()
        second["artifact_id"] = first["artifact_id"]
        with self.assertRaisesRegex(ValueError, "qualification_receipt_binding"):
            self.result()
        self.report["items"][1] = deepcopy(self.report["items"][0])
        with self.assertRaisesRegex(ValueError, "qualification_matrix"):
            self.result()


if __name__ == "__main__":
    unittest.main()
