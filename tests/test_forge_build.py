"""建置入口的隔離、版本、錯誤及快取回歸。"""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless, mock

from b3d import B3DError, forge_build as build, forge_source, store


class BuildTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dest = Path(temp.name).resolve()
        self.root = self.dest / "ws"
        store.init(self.root, "build")
        self.src = self.dest / "source"
        self.src.mkdir()
        (self.src / "main.cpp").write_text("int main(){return 0;}\n")
        self.req = {"operation": "engine.build", "parameters": {"name": "custom"}}

    def fork(self):
        with mock.patch("b3d.engine.probe_path", return_value={"available": False}):
            forge_source.dispatch(self.root, {"operation": "engine.fork",
                                             "parameters": {"name": "custom", "path": str(self.src)}})

    def test_invalid_profile_and_cpu(self):
        for settings in ({"profile": "invalid"}, {"jobs": 0}, {"jobs": True}):
            with self.assertRaises(B3DError) as error:
                build.freeze(self.root, {"parameters": {"name": "custom", **settings}})
            self.assertEqual(error.exception.code, "INVALID_ARGUMENT")

    def test_build_never_switches_profiles(self):
        self.fork()
        self.req["parameters"]["preflight"] = True
        with mock.patch("b3d.forge_extension.build") as other, mock.patch("b3d.forge_channel.register") as reg:
            result = build.dispatch(self.root, self.req)
            self.assertFalse(result["available"])
            self.assertIn("CMakeLists.txt", result["missing"])
            self.assertEqual(result["profile"], "release")
            self.assertEqual(json.loads(Path(result["manifest"]).read_bytes())["status"], "preflight")
            reg.assert_not_called()
            other.assert_not_called()

    def test_failure_logs_and_locked_snapshot(self):
        self.fork()
        self.req["parameters"]["profile"] = "extension"
        frozen = build.freeze(self.root, self.req)
        failure = B3DError("BUILD_FAILED", "compile", {"log": "extension.log"})
        with mock.patch("b3d.forge_channel.register") as reg, mock.patch("b3d.forge_extension.build", side_effect=failure):
            with self.assertRaises(B3DError) as error:
                build.dispatch(self.root, frozen)
            self.assertEqual(error.exception.details["log"], "extension.log")
            self.assertEqual(json.loads(Path(error.exception.details["manifest"]).read_bytes())["status"], "failed")
            (Path(frozen["_snapshot"]["path"]) / "main.cpp").write_text("changed")
            with self.assertRaises(B3DError) as error:
                build.dispatch(self.root, frozen)
            self.assertEqual(error.exception.code, "REVISION_CONFLICT")
            reg.assert_not_called()

    def test_incremental_worktree_and_busy_lock(self):
        target = self.dest / "scratch"
        with build._lock(self.dest):
            with self.assertRaises(B3DError) as error, build._lock(self.dest):
                self.fail("不得同時寫入編譯快取")
            self.assertEqual(error.exception.code, "RESOURCE_EXHAUSTED")
            self.assertEqual(build._sync(self.src, target, self.dest / "record"), 1)
            stamp = (target / "main.cpp").stat().st_mtime_ns
            self.assertEqual(build._sync(self.src, target, self.dest / "record"), 0)
            self.assertEqual(stamp, (target / "main.cpp").stat().st_mtime_ns)
            (self.src / "main.cpp").write_text("int main(){return 1;}\n")
            (target / "unused").write_text("prior")
            self.assertEqual(build._sync(self.src, target, self.dest / "record"), 2)
            self.assertEqual((self.dest / "record/superseded/unused").read_text(), "prior")
            self.assertEqual((target / "main.cpp").read_bytes(), (self.src / "main.cpp").read_bytes())
        self.assertFalse((self.dest / ".building").exists())

    @skipUnless(os.environ.get("B3D_TEST_COMPILER") == "1", "需要 CMake、Ninja 與 C++ 編譯器")
    def test_native_cmake_pipeline_with_fixture(self):
        # 此處只驗證真正的 CMake、Ninja、編譯、安裝及來源隔離，不登錄測試程式為 Blender。
        header = self.src / "source/blender/blenkernel/BKE_blender_version.h"
        header.parent.mkdir(parents=True)
        header.touch()
        (self.src / "CMakeLists.txt").write_text(
            "cmake_minimum_required(VERSION 3.20)\nproject(B3DTest LANGUAGES CXX)\n"
            "add_executable(blender main.cpp)\ninstall(TARGETS blender RUNTIME DESTINATION .)\n"
        )
        self.fork()
        with mock.patch("b3d.forge_channel.register", return_value={"build_id": "fixture"}):
            try:
                result = build.dispatch(self.root, self.req)
            except B3DError as exc:
                self.fail(str(exc.details))
        self.assertTrue(Path(result["path"]).is_file())
        self.assertTrue(Path(result["path"]).is_relative_to(self.root))
        self.assertFalse((self.src / "CMakeCache.txt").exists())
        self.assertEqual(result["files_updated"], 3)
