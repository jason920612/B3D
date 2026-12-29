"""選配轉向研究的來源、版本鎖及授權。實際編譯另由雙平台驗收。"""
from hashlib import sha256
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from b3d import B3DError, m19linux
from b3d import m19source as source
from b3d.m19state import save


class ScorerSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tree = source.source_tree(source.SCORER)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name).resolve()

    def test_only_explicit_mode_permits_replacing_existing_scorer(self):
        self.assertEqual(self.tree, source.source_tree(["physics", "npc"]))
        self.assertEqual({name for name in self.tree if name.startswith("game/play/")},
                         {"game/play/npc_intent.hpp", "game/play/npc_motion.hpp"})
        editable = [n for n in self.tree if source.editable(self.tree, n, source.SCORER)]
        self.assertEqual(editable, [source.SCORER_PATH])
        self.assertFalse(source.editable(self.tree, source.SCORER_PATH))
        for path, action in ((source.SCORER_ABI, "replace"), ("game/npc/steer.cpp", "replace"),
                             ("game/src/memory.cpp", "replace"), (source.SCORER_PATH, "delete"),
                             ("game/npc/clearance/registration.cmake", "replace")):
            with self.subTest(path=path), self.assertRaises(B3DError) as err:
                source.change_source(self.tree, [dict(path=path, action=action)], source.SCORER)
            self.assertEqual(err.exception.code, "PERMISSION_DENIED")

    def test_build_command_keeps_existing_modes_unmodified(self):
        tools = {name: name for name in ("cmake", "ninja", "clang++")}
        for modules in (source.SCORER, ["physics", "npc"]):
            _, _, (cmd, _) = m19linux._commands(tools, modules)
            self.assertIn("-DB3D_MODULE_LIST=physics,npc", cmd)
            self.assertEqual("-DB3D_NPC_CLEARANCE=ON" in cmd, modules == source.SCORER)

    def test_missing_and_mismatched_library_lock(self):
        policy = source.steering_policy(self.tree)
        with self.assertRaises(B3DError):
            source.scorer_artifacts(self.d, self.tree, source.SCORER, {})
        library = self.d / ("b3d_npc_clearance.lib" if sys.platform == "win32" else "libb3d_npc_clearance.a")
        library.write_bytes(b"library")
        header = self.d / "generated/npc_clearance.hpp"
        header.parent.mkdir()
        header.write_text('#pragma once\n#define B3D_CLEARANCE_DIGEST "{}"\n'
                          '#define B3D_CLEARANCE_BINARY "{}"\n'.format(
                              policy["digest"], sha256(b"library").hexdigest()))
        artifacts = {}
        result = source.scorer_artifacts(self.d, self.tree, source.SCORER, artifacts)
        self.assertEqual(set(artifacts), {str(library), str(header)})
        self.assertEqual(result["steering_policy"]["binary_sha256"], artifacts[str(library)])
        library.write_bytes(b"other")
        with self.assertRaises(B3DError) as err:
            source.scorer_artifacts(self.d, self.tree, source.SCORER, {})
        self.assertEqual(err.exception.code, "PLAN_EXPIRED")

    def test_source_plan_trust_and_stale_policy(self):
        path = source.SCORER_PATH
        before = source.preview(self.d, "source", "baseline", dict(paths=[path], modules=source.SCORER))
        file, = before["files"]
        self.assertTrue(file["editable"])
        self.assertEqual(file["digest"], before["steering_policy"]["source_sha256"])
        change = dict(path=path, old_digest=file["digest"], action="replace", content=file["content"] + "\n")
        proposed = source.preview(self.d, "patch", "baseline", dict(
            changes=[change], modules=source.SCORER, source_digest=before["source_digest"]))
        params = dict(patch_id=proposed["patch_id"], source_digest=before["source_digest"],
                      suite_id="other", budget={}, gates={}, hypothesis="狀態鎖")
        with self.assertRaises(B3DError) as err:
            source.plan_research(self.d, "baseline", params)
        self.assertEqual(err.exception.code, "INVALID_ARGUMENT")
        params["suite_id"] = source.SCORER_SUITE
        plan = source.plan_research(self.d, "baseline", params)
        policy = plan["candidate_steering_policy"]
        self.assertNotEqual(policy["digest"], before["steering_policy"]["digest"])
        self.assertEqual(policy, proposed["candidate_steering_policy"])
        self.assertEqual(plan["module_impact"]["qualification"], "exploration_only")
        self.assertIn("M14-A05", plan["affected_tests"])
        self.assertIn("M15-A06", plan["affected_tests"])
        key = plan["research_plan_id"]
        with patch.dict(os.environ, B3D_RESEARCH_TRUSTED_DIGEST=policy["digest"]), self.assertRaises(B3DError) as err:
            source.build(self.d, key)
        self.assertEqual(err.exception.code, "CAPABILITY_UNAVAILABLE")
        policy["digest"] = before["steering_policy"]["digest"]
        save(self.d, key, plan)
        with self.assertRaises(B3DError) as err:
            source.build(self.d, key)
        self.assertEqual(err.exception.code, "PLAN_EXPIRED")
        self.assertFalse((self.d / ("attempts-" + key + ".json")).exists())
