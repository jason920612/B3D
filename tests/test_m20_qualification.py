"""Qualification is recomputed from local packages and field receipts, never a saved verdict."""
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from b3d import m20
from scripts import m20_qualification as q
from scripts import m20_independent as field
from scripts import m20_readiness as ready


ROOT = Path(__file__).resolve().parents[1]
QA = ROOT/".runtime/m20/headland"
DOC = ROOT/"docs/game"
WSL_EXTRA = ROOT/".runtime/m20/field-headland-extra-linux-556e7d43"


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
    @unittest.skipUnless((WSL_EXTRA/"run.json").is_file() and (QA/"packages/index.json").is_file(),
                         "Requires original Headland WSL editor extension")
    def test_wsl_editor_extension_replays_but_is_not_an_independent_machine(self):
        index_path = QA/"packages/index.json"
        _, run = field.pin_file(WSL_EXTRA/"run.json", "8ed075a3945f7e7ca627cf43eaa419f18f5641e93b6b235b51421070639c0c99")
        _, host = field.pin_file(WSL_EXTRA/"before.json", run["before_sha256"])
        index = field.read_index(index_path, run["index_sha256"])
        request = {**run, **field.package(index, "editor", run["platform"])}
        root = WSL_EXTRA/"host/evidence"
        hashes = field.verify_raw(root, run["host_checksums_sha256"])
        extra = field.editor_extra(root, index_path, request, host, hashes, True)
        self.assertEqual(extra, dict(interactive_editor_viewport=False, independent_editor_stream=False,
                                    evidence_sha256="b02b23cf09bd64c57610b17499d089a8740bd2e5435b029e0cee4a0fc6fd66c4"))
        with self.assertRaisesRegex(ValueError, "field_not_independent"):
            field.check_machine(WSL_EXTRA, run, request, {})

    def test_require_independent_includes_new_scope(self):
        argv = ["ready", "--source", "tree", "--manifest", "manifest", "--manifest-sha256", "1"*64]
        checks = dict(local_workflows_complete=True, inventory_valid=True, independent_cells=8, required_cells=8)
        with patch.object(ready, "evaluate", return_value={"checks": checks}), redirect_stdout(StringIO()):
            with patch("sys.argv", argv):
                self.assertEqual(ready.main(), 0)
            with patch("sys.argv", argv + ["--require-independent"]):
                self.assertEqual(ready.main(), 1)
                checks["independent_requirements_complete"] = False
                self.assertEqual(ready.main(), 1)
                checks["independent_requirements_complete"] = True
                self.assertEqual(ready.main(), 0)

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
            if product == "editor":
                signatures.update(editor_stream_required=True,
                                  editor_extra=dict(interactive_editor_viewport=True, independent_editor_stream=True,
                                                    evidence_sha256=m20.digest(["extra", platform])))
            items.append(dict(row, local_evidence="local", independent_machine="verified", independent_issues=[], blockers=[],
                              independent_receipt=dict(row, routes=routes, **signatures)))
        self.report = dict(index_sha256=m20.digest(self.index), release_id=self.index["release_id"],
                           manifest_sha256=self.options["pin"], field_policy_sha256="e"*64,
                           checks=dict(local_workflows_complete=True, pinned_evidence_complete=True,
                                       inventory_valid=True, required_cells=8, local_cells=8,
                                       independent_cells=8, independent_invalid=0, required_editor_streams=2,
                                       independent_requirements_complete=True),
                           items=items, issues=[], clean_host_verified=True,
                           blockers=["distribution_approval_unverified", "signing_unverified"])
        self.network = dict(schema="b3d.field.network.1", verified=True, issues=[],
                            routes=[dict(player=p, server=s, proof=m20.digest([p, s]))
                                    for p in q.GRAPHICS for s in q.GRAPHICS])
        self.report["independent_network"] = field.network_evidence(self.network, field.network_receipts(self.report))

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

    def test_eight_clean_cells_six_routes_do_not_replace_supplemental_proofs(self):
        del self.report["independent_network"]
        del self.report["items"][0]["independent_receipt"]["editor_extra"]
        result = self.result()
        self.assertFalse(result["qualified"])
        self.assertTrue(all(row["verified"] for row in result["receipts"]))
        self.assertEqual(sum(len(r["routes"]) for r in result["receipts"]), 6)
        self.assertTrue(set(field.SUPPLEMENTAL) <= set(result["blockers"]))

    def test_unknown_or_unresolved_blockers_fail_closed(self):
        for reason in (*field.SUPPLEMENTAL, "extra_condition_without_proof"):
            for row in (self.report, self.report["items"][0]):
                with self.subTest(reason=reason):
                    row["blockers"].append(reason)
                    self.assertFalse(self.result()["qualified"])
                    row["blockers"].pop()

    def test_legacy_editor_still_requires_viewport_but_not_an_absent_stream_feature(self):
        del self.report["checks"]["required_editor_streams"]
        for item in self.report["items"]:
            if item["product"] == "editor":
                item["independent_receipt"]["editor_stream_required"] = False
                item["independent_receipt"]["editor_extra"]["independent_editor_stream"] = False
        self.assertTrue(self.result()["qualified"])
        self.report["items"][0]["independent_receipt"]["editor_extra"]["interactive_editor_viewport"] = False
        self.assertIn(field.VIEWPORT, self.result()["blockers"])

    def test_four_distinct_network_pairs_must_bind_to_latest_runs(self):
        self.report["items"][1]["independent_receipt"]["challenge"] = "9"*64
        self.assertIn(field.NETWORK, self.result()["blockers"])
        routes = self.report["independent_network"]["routes"]
        routes[-1] = deepcopy(routes[0])
        with self.assertRaisesRegex(ValueError, "field_network_routes"):
            self.result()

    def test_recheck_replaces_previous_network_coverage(self):
        helper = Mock()
        helper.verify.side_effect = [dict(verified=False), self.network]
        with patch.dict("sys.modules", {"scripts.m20_field_network": helper}):
            field.attach_supplemental(self.report, Path("index.json"), Path("store"), {})
            self.assertFalse(self.result()["qualified"])
            self.assertNotIn("independent_network", self.report)
            self.assertIn(field.NETWORK, self.report["items"][1]["blockers"])
            field.attach_supplemental(self.report, Path("index.json"), Path("store"), {})
            self.assertEqual(len(helper.verify.call_args.args[-1]), 4)
            self.assertTrue(self.result()["qualified"])
            self.assertEqual(self.report["checks"]["independent_network_routes"], 4)
            self.assertEqual(self.report["checks"]["independent_viewports_observed"], 2)
            self.assertEqual(self.report["checks"]["independent_editor_streams_observed"], 2)

    def test_network_receipts_without_an_admission_database_do_not_qualify(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            index_path = root/"index.json"
            index = deepcopy(self.index)
            for row in index["packages"]:
                suffix = ".zip" if row["platform"] == "windows-x64" else ".tar.gz"
                row["filename"] = "b3d-{product}-{platform}".format(**row) + suffix
            del index["release_id"]
            index["external_distribution"] = False
            index["release_id"] = m20.digest(index)
            index_path.write_bytes(m20.encode(index))
            field.attach_supplemental(self.report, index_path, root, {})
            self.assertNotIn("independent_network", self.report)
            self.assertEqual(self.report["independent_network_issues"], ["network_inputs_invalid"])
            self.assertIn(field.NETWORK, self.result()["blockers"])
            self.assertFalse((root/"field.sqlite3").exists())

    def test_editor_extension_matches_countersigned_inventory(self):
        helper = Mock()
        hashes = {"editor-extra/response.json": "8"*64}
        helper.verify.return_value = dict(interactive_editor_viewport=True, independent_editor_stream=True,
                                          evidence_sha256=m20.digest(hashes))
        args = (Path("root"), Path("index.json"), {}, {}, hashes, True)
        with patch.dict("sys.modules", {"scripts.m20_field_editor_extra": helper}):
            self.assertEqual(field.editor_extra(*args), helper.verify.return_value)
            hashes["editor-extra/response.json"] = "7"*64
            with self.assertRaisesRegex(ValueError, "field_editor_extra"):
                field.editor_extra(*args)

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
