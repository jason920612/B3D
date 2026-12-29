"""Verify which player changes affect the server's native compatibility ID."""
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


@unittest.skipUnless(shutil.which("cmake") and shutil.which("ninja"), "CMake and Ninja required")
class NetworkFingerprint(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32" and not shutil.which("cl"), "MSVC developer shell required")
    def test_entry_changes_do_not_change_authority(self):
        game = Path(__file__).resolve().parents[1] / "game"
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("network", "play", "src"):
                shutil.copytree(game / name, root / name)
            (root / "CMakeLists.txt").write_text("""
cmake_minimum_required(VERSION 3.25)
project(fingerprint LANGUAGES CXX)
add_library(b3d_core STATIC)
target_precompile_headers(b3d_core PRIVATE <string>)
set(B3D_HAS_PLAY ON)
include(network/module.cmake)
file(WRITE "${CMAKE_BINARY_DIR}/network-id" "${net_digest}")
""", encoding="utf8")

            def configure():
                result = subprocess.run(["cmake", "-S", ".", "-B", "build", "-G", "Ninja"],
                                        cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                self.assertEqual(result.returncode, 0, result.stdout)
                value = (root / "build/network-id").read_text(encoding="ascii")
                self.assertRegex(value, "^[0-9a-f]{64}$")
                return value

            baseline = configure()
            for name in ("entry.hpp", "save.hpp", "main.cpp", "session.cpp"):
                path = root / "play" / name
                self.assertTrue(path.is_file())
                with path.open("ab") as stream:
                    stream.write(b"\n// fingerprint test\n")
                if name == "session.cpp":
                    self.assertNotEqual(configure(), baseline)
                else:
                    self.assertEqual(configure(), baseline)
