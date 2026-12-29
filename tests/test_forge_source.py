import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from b3d import B3DError, forge_source, store


class SourceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name)
        self.origin = self.base / "origin"
        self.origin.mkdir()
        self.work = self.base / "work"
        store.init(self.work, "m4")
        self.file = self.origin / "sample.cpp"
        self.file.write_bytes(b"int count = 1;\n")
        self.patch = self.base / "update.patch"
        self.patch.write_bytes(b"--- a/sample.cpp\n+++ b/sample.cpp\n@@ -1 +1 @@\n"
                               b"-int count = 1;\n+int count = 2;\n")
        probe = patch("b3d.forge_source.engine.probe_path",
                      return_value={"build_id": "sha256:test", "path": "official.exe"})
        probe.start()
        self.addCleanup(probe.stop)
        self.initial = self.fork("dev")
        self.digest = self.initial["source_digest"]

    def fork(self, name, **kw):
        args = {"from": "official", "path": str(self.origin)} if not kw else kw
        return forge_source.dispatch(self.work, {"operation": "engine.fork",
                                                 "parameters": dict(args, name=name)})

    def source(self, engine="dev", **params):
        return forge_source.dispatch(self.work, {"operation": "engine.source",
                                                 "parameters": dict(params, engine=engine)})

    def test_apply_read_diff_reopen_and_export(self):
        new = self.source(apply=str(self.patch), base=self.digest)
        self.assertEqual(new["parent_digest"], self.digest)
        self.assertNotEqual(new["source_digest"], self.digest)
        self.assertNotEqual(new["path"], self.initial["path"])
        self.assertEqual(self.source(read="sample.cpp")["content"], "int count = 2;\n")
        old = self.source(read="sample.cpp", base=self.digest)
        self.assertEqual(old["content"], self.file.read_text(encoding="utf-8"))
        info = self.source(diff=True)
        self.assertEqual(info["changed"], ["sample.cpp"])
        self.assertIn("+int count = 2;", info["diff"])
        child = self.fork("child", **{"from": "dev"})
        self.assertEqual(child["source_digest"], new["source_digest"])
        self.assertNotEqual(child["path"], new["path"])
        self.assertEqual(self.source(engine="child", diff=True)["changed"], [])
        target = self.base / "export"
        self.source(export=str(target))
        self.assertEqual((target / "sample.cpp").read_bytes(), b"int count = 2;\n")
        with self.assertRaises(B3DError):
            self.source(export=str(target))

    def test_reject_traversal_bad_patch_and_baseline_write(self):
        self.patch.write_bytes(b"--- a/../outside\n+++ b/../outside\n@@ -0,0 +1 @@\n+oops\n")
        for params in (dict(read="../origin/sample.cpp"), dict(read=str(self.file)),
                       dict(apply=str(self.patch), base=self.digest),
                       dict(engine="official", apply=str(self.patch), base=self.digest),
                       dict(apply=str(self.patch))):
            with self.assertRaises(B3DError):
                self.source(**params)
        self.assertEqual(list(self.base.rglob("outside")), [])
        self.assertEqual(self.source()["source_digest"], self.digest)
        self.assertEqual(self.file.read_bytes(), b"int count = 1;\n")

    def test_simultaneous_modifications(self):
        def submit(_):
            try:
                self.source(apply=str(self.patch), base=self.digest)
                return "ok"
            except B3DError as error:
                return error.code
        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(submit, [1, 2]), ["ok", "REVISION_CONFLICT"])
        self.assertEqual(self.source(read="sample.cpp")["content"], "int count = 2;\n")

    def test_build_id_locked_and_post_edit_detected(self):
        with patch("b3d.forge_channel.resolve", return_value={"profile": "extension",
                                                             "source_digest": self.digest}):
            old = self.fork("replay", **{"from": "sha256:candidate"})
            self.assertEqual(old["requested_build_id"], "sha256:candidate")
        (Path(self.initial["path"]) / "sample.cpp").write_bytes(b"external edit")
        with self.assertRaises(B3DError) as caught:
            forge_source.snapshot(self.work, "dev")
        self.assertEqual(caught.exception.code, "REVISION_CONFLICT")
        self.assertEqual(self.source(engine="replay")["source_digest"], self.digest)
        self.assertEqual(self.file.read_bytes(), b"int count = 1;\n")


if __name__ == "__main__":
    unittest.main()
