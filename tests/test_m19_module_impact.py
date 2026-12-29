"""研究補丁的實際差異、完整沿革與驗收門檻。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import B3DError, m19_module_impact as impact, m19source, m19validation
from b3d.m19state import file_digest, save


class ModuleImpactTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name).resolve()

    def plan(self, paths, base="baseline"):
        plan = dict(build_id=base, changed_paths=paths, affected_tests=["M19-A05", "M19-A08"])
        impact.extend_plan(plan, self.d)
        return plan

    def test_module_contract_covers_every_editable_domain(self):
        self.assertEqual(set(impact.DOMAINS), set(m19source.MODULE_FILES))
        for module, files in m19source.MODULE_FILES.items():
            paths = ["game/" + module + "/" + name for name in files.split()]
            plan = self.plan(paths)
            rules = plan["module_impact"]
            self.assertEqual(rules["modules"][module]["paths"], sorted(paths))
            self.assertEqual(rules["qualification"], "exploration_only")
            self.assertEqual(len(set(plan["affected_tests"])), len(plan["affected_tests"]))
            self.assertTrue(set(rules["modules"][module]["tests"]) <= set(plan["affected_tests"]))

    def test_existing_profiles_are_unmodified(self):
        for path in ("game/src/memory.cpp", "game/trial/query.hpp"):
            plan = self.plan([path])
            self.assertNotIn("module_impact", plan)
            self.assertIsNone(impact.verify_plan(plan, dict(build_id="baseline", source_files={path:"a"}),
                                                 dict(source_files={path:"b"}), self.d))

    def test_mixed_patch_cannot_override_module_requirements(self):
        paths = ["game/src/memory.cpp", "game/trial/query.hpp", "game/network/live.cpp"]
        rules = self.plan(paths)["module_impact"]
        for verdict in ("fail", "inconclusive", "pass"):
            gates = dict(verdict=verdict, reason="prior")
            impact.record_gaps(gates, rules)
            self.assertEqual(gates["verdict"], "fail" if verdict == "fail" else "inconclusive")
            self.assertIn("M15-A03", gates["missing_domain_tests"])
            if verdict != "pass":
                self.assertEqual(gates["reason"], "prior")

    def test_reverted_parent_and_child_still_require_module_review(self):
        path = "game/play/quest.cpp"
        save(self.d, "baseline", dict(source_files={path:"a"}))
        for tag, parent, content in (("one","baseline","b"), ("two","one","a")):
            save(self.d, tag, dict(build_id=tag, base_build_id=parent, changed_paths=[],
                                   source_files={path: content}))
        plan = self.plan(["game/src/memory.cpp"], "two")
        self.assertIn("M10-A03", plan["affected_tests"])
        plan["module_impact"]["version"] = "older"
        with self.assertRaises(B3DError) as raised:
            impact.verify_plan(plan, dict(build_id="two", source_files={path:"a"}),
                               dict(source_files={path:"a"}), self.d)
        self.assertEqual(raised.exception.code, "PLAN_EXPIRED")

    def test_unreported_source_change_and_unknown_module_are_rejected(self):
        plan = self.plan(["game/src/memory.cpp"])
        for path in ("game/physics/solver.cpp", "game/future/new.cpp"):
            with self.assertRaises(B3DError) as raised:
                impact.verify_plan(plan, dict(build_id="baseline", source_files={path:"a"}),
                                   dict(source_files={path:"b"}), self.d)
            self.assertEqual(raised.exception.code, "PLAN_EXPIRED")

    def test_cycle_is_rejected(self):
        save(self.d, "one", dict(build_id="one", base_build_id="one", changed_paths=[], source_files={}))
        with self.assertRaises(B3DError):
            self.plan(["game/src/memory.cpp"], "one")

    def test_passing_general_route_still_has_no_module_qualification(self):
        path = "game/physics/solver.cpp"
        plan = dict(self.plan([path]), source_digest="a", candidate_source_digest="b", gates={},
                    suite_id="lighthouse_route_v1", research_plan_id="rp-test", patch_id="patch-test",
                    budget=dict(max_wall_seconds=60, max_storage_bytes=2**20))
        for tag, seed in (("baseline","a"), ("candidate-test","b")):
            directory = self.d / tag
            source = directory / path
            source.parent.mkdir(parents=True)
            source.write_text(seed)
            files = {path:file_digest(source)}
            save(self.d, tag, dict(build_id=tag, source_root=str(directory), source_files=files,
                 research_plan_id="rp-test", base_build_id="baseline", modules=["physics", "play", "trial"],
                 executable=str(source), sha256=files[path], source_digest=seed, artifacts={str(source):files[path]},
                 dependencies={}, toolchain={}, toolchain_digest="same", command=[], changed_paths=[path]))
        save(self.d, "patch-test", {})
        save(self.d, "rp-test", plan)
        request = dict(targets=["candidate-test"], request_id="check", parameters=dict(research_plan_id="rp-test"))
        with patch("b3d.m19validation.directory", return_value=self.d), \
             patch.dict("os.environ", B3D_RESEARCH_TRUSTED_DIGEST="b", B3D_RESEARCH_GRANTS="promote"), \
             patch("b3d.m19validation._route", return_value=({}, dict(verdict="pass"))):
            report = m19validation.validate(self.d, request)
            self.assertFalse(report["eligible"])
            self.assertEqual(report["verdict"], "inconclusive")
            self.assertIn("M09-A01", report["gates"]["missing_domain_tests"])
            self.assertIn(str(Path(impact.__file__)), report["artifacts"])
            request["parameters"] = dict(expected="baseline", validation_id=report["validation_id"], channel="preview")
            with self.assertRaises(B3DError) as raised:
                m19validation.promote(self.d, request)
            self.assertEqual(raised.exception.code, "PLAN_EXPIRED")
            self.assertFalse((self.d / "channels.json").exists())
