"""研究交接測試。真實測量需要明確指定可信任的 M19 建置與本地 M20 輸入。"""
import json
import os
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from b3d import B3DError, m19state as state, m19validation, m20_research, store
from scripts.m20_candidate import call


class ResearchHandoff(unittest.TestCase):
    def test_binding_scope(self):
        host = m20_research.HOST
        build = {"sha256": "a"*64}
        row = dict(product="editor", platform="windows-x64", files={host: build["sha256"]})

        def binding(scope="headless_memory", platform="windows-x64"):
            return m20_research._binding(row, build, scope, platform)

        self.assertEqual(binding()["status"], "editor_host_sha256_match")
        self.assertEqual(binding("isolated_benchmark")["status"], "unbound")
        self.assertEqual(binding(platform="linux-x64")["reason"], "different_platform")
        row["files"][host] = "b"*64
        self.assertEqual(binding()["reason"], "different_host")
        row.update(product="server", files={})
        self.assertEqual(binding()["reason"], "no_editor_host")

    @unittest.skipUnless(os.getenv("B3D_M20_TEST_CANDIDATE"), "需提供可信任的候選清單")
    def test_real_handoff(self):
        manifest = Path(os.environ["B3D_M20_TEST_CANDIDATE"]).resolve()
        b = state.load(manifest.parent, manifest.stem)
        self.assertEqual(os.getenv("B3D_RESEARCH_TRUSTED_DIGEST"), b["source_digest"])
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()/"workspace"
        store.init(root, "研究交接")
        d = state.directory(root, {})
        bid, pid = b["build_id"], b["research_plan_id"]
        for key in (bid, pid, b["patch_id"], b["base_build_id"]):
            state.save(d, key, state.load(manifest.parent, key))
        report = m19validation.validate(root, dict(request_id=uuid4().hex, targets=[bid],
                                                  parameters={"research_plan_id": pid}))
        self.assertTrue(report["eligible"], report["verdict"])
        vid = report["validation_id"]
        platform = "windows-x64" if os.name == "nt" else "linux-x64"
        params = dict(products=["server"], platforms=[platform], validation_id=vid)
        if os.getenv("B3D_M20_TEST_BUILD"):
            params["build_dirs"] = {platform: os.environ["B3D_M20_TEST_BUILD"]}
        plan = call(root, "plan", params)
        build = call(root, "build", {"plan_id": plan["plan_id"]})
        release = {"release_id": build["release_id"]}
        self.assertFalse(call(root, "verify", release)["report"]["stable"])
        index = call(root, "inspect", release)["index"]
        proof = index["validation"]
        self.assertEqual(proof["bindings"][0]["status"], "unbound")
        self.assertEqual(proof["raw_digest"], report["raw_digest"])
        self.assertFalse(proof["release_qualified"] or index["external_distribution"])
        self.assertNotIn(str(root), json.dumps(proof).replace("\\\\", "\\"))
        self.assertNotIn("build_command", proof["reproduce"])
        switch = dict(release, channel="preview", expected_generation=0, expected_release_id=None)
        raw = d/(report["raw_id"]+".json")
        moved = raw.rename(raw.with_suffix(".missing"))
        for op, args in (("promote", switch), ("verify", release), ("build", {"plan_id": plan["plan_id"]})):
            with self.assertRaises(B3DError) as error:
                call(root, op, args)
            self.assertEqual(error.exception.code, "PLAN_EXPIRED")
            self.assertIn({"path": str(raw), "sha256": report["raw_digest"]}, error.exception.details["missing"])
        moved.rename(raw)
        with self.assertRaises(B3DError) as error:
            call(root, "promote", switch)
        self.assertEqual(error.exception.code, "EXECUTION_FAILED")
        call(root, "verify", release)
        state.save(d, "validations", {bid: "validation-" + uuid4().hex})
        with self.assertRaises(B3DError) as error:
            call(root, "promote", switch)
        self.assertEqual(error.exception.code, "PLAN_EXPIRED")
        self.assertEqual(call(root, "inspect", release)["channels"], [])
        state.save(d, "validations", {bid: vid})
        # 即便本機報告與摘要一起被錯誤重寫，來源清單和重現請求仍須相符。
        for change in (dict(eligible=False), dict(environment={}), dict(dependencies={"other": True}),
                       dict(source_digest="0"*64), dict(reproduce={}), dict(raw_digest="0"*64)):
            altered = dict(report, **change)
            state.save(d, vid, altered)
            state.save(d, "report_digests", {vid: state.digest(altered)})
            with self.assertRaises(B3DError) as error:
                call(root, "plan", params)
            self.assertEqual(error.exception.code, "PLAN_EXPIRED")
        state.save(d, vid, report)
        state.save(d, "report_digests", {vid: state.digest(report)})
        call(root, "verify", release)
        self.assertEqual(call(root, "promote", switch)["event"]["generation"], 1)
