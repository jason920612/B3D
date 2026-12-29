"""Ensure that distribution staging follows the exact player backend configuration."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b3d import B3DError, m20
from b3d import store
from scripts.m20_candidate import call


class PlayerInputs(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.marker = self.root/"b3d-player-backends.txt"

    def test_windows_requires_both_shader_pairs_even_when_missing(self):
        self.marker.write_text("d3d12\nvulkan\nsoftware\n", encoding="ascii")
        paths = m20.inputs(self.root, "player", "windows-x64")
        self.assertEqual({n for n in paths if n.startswith("shaders/")},
                         {"shaders/vs.spv", "shaders/ps.spv", "shaders/vs.dxil", "shaders/ps.dxil"})
        self.assertIn(self.marker, paths.values())
        self.assertFalse(any(n.startswith("shaders/") for n in
                             m20.inputs(self.root, "server", "windows-x64")))

    def test_build_path_locks_plan_without_revising_embedded_world(self):
        ws = self.root/"workspace"
        store.init(ws,"release")
        build = self.root/"build"
        build.mkdir()
        params = dict(products=["server"],platforms=["linux-x64"],
                      build_dirs={"linux-x64":str(build)})
        server = build/"b3d-server"
        server.write_bytes(b"\x7fELF\x02\x01"+bytes(12)+b">\0"+bytes(44))
        (build/"b3d-install").write_bytes(server.read_bytes())
        cache = build/"CMakeCache.txt"
        cache.write_text("CMAKE_CACHEFILE_DIR:INTERNAL=/build/a")
        a = call(ws,"plan",params)["plan"]
        self.assertTrue(a["can_build"])
        cache.write_text("CMAKE_CACHEFILE_DIR:INTERNAL=/build/b")
        b = call(ws,"plan",params)["plan"]
        self.assertNotEqual(a["plan_id"],b["plan_id"])
        self.assertEqual(a["worlds"],b["worlds"])
        with self.assertRaises(B3DError) as exc:
            call(ws,"build",dict(plan_id=a["plan_id"]))
        self.assertEqual(exc.exception.code,"PLAN_EXPIRED")
        server.write_bytes(server.read_bytes()+b"changed")
        self.assertNotEqual(b["worlds"],call(ws,"plan",params)["plan"]["worlds"])

    def test_linux_vulkan_and_legacy(self):
        legacy = m20.inputs(self.root, "player", "linux-x64")
        self.assertEqual(set(legacy), {"b3d-install", "b3d-player", "b3d-client"})
        self.marker.write_text("vulkan\nsoftware\n", encoding="ascii")
        actual = m20.inputs(self.root, "player", "linux-x64")
        self.assertEqual(set(actual)-set(legacy),
                         {self.marker.name, "shaders/vs.spv", "shaders/ps.spv"})
        deps = m20.requirements("player", "linux-x64", m20.player_backends(self.root, "linux-x64"))
        self.assertTrue(any("libvulkan.so.1" in dep for dep in deps))

    def test_reject_empty_duplicate_and_platform_mismatch(self):
        for marker in ("", "d3d12", "vulkan\nvulkan", "unknown"):
            with self.subTest(marker=marker), self.assertRaises(B3DError):
                self.marker.write_text(marker, encoding="ascii")
                m20.inputs(self.root, "player", "linux-x64")
