from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from b3d import B3DError, m19linux
from b3d.m19source import DEFAULT


class LinuxConfiguration(unittest.TestCase):
    def test_unsupported_kernel_and_architecture(self):
        for system, machine in (("darwin", "x86_64"), ("linux", "aarch64")):
            with patch.object(sys, "platform", system), patch.object(m19linux.platform, "machine", return_value=machine):
                with self.assertRaises(B3DError) as error:
                    m19linux.preflight(DEFAULT)
                self.assertEqual(error.exception.code, "CAPABILITY_UNAVAILABLE")

    def test_host_compiles_both_probes_without_player(self):
        tools = {k: "/bin/" + k for k in ("clang++", "cmake", "ninja")}
        program, probes, (configure, build) = m19linux._commands(tools, DEFAULT)
        self.assertEqual(program, "b3d-game")
        self.assertEqual(probes, {"memory_test": "memory_test", "memory_probe": "m19_memory_probe"})
        self.assertIn("-DB3D_RESEARCH_HOST_ONLY=ON", configure)
        self.assertIn("-DBUILD_TESTING=ON", configure)
        self.assertEqual(build[3:], ["--parallel", "2", "--target", program, *probes.values()])


@unittest.skipUnless(sys.platform == "linux", "Linux process groups")
class LinuxBudget(unittest.TestCase):
    @patch.object(m19linux, "preflight", return_value={"clang++": "/bin/clang++"})
    def test_deadline_and_storage_stop_before_compilation(self, _preflight):
        tree = {"game/trial/query.hpp": b"#pragma once"}
        with TemporaryDirectory() as temp, patch.object(m19linux.subprocess, "Popen") as popen:
            for n, (quota, seconds) in enumerate([(1, 60), (10000, -1)]):
                with self.assertRaises(B3DError) as error:
                    m19linux.compile_tree(Path(temp) / str(n), tree, ["trial"], time.monotonic() + seconds, quota)
                self.assertEqual(error.exception.code, "RESOURCE_EXHAUSTED")
            popen.assert_not_called()

    def test_stop_releases_grandchild_lock(self):
        import fcntl

        with TemporaryDirectory() as temp:
            folder = Path(temp)
            lock = folder / "grandchild"
            ready = folder / "ready"
            deadline = time.monotonic() + 10

            def limit():
                if ready.exists() or time.monotonic() > deadline:
                    raise B3DError("RESOURCE_EXHAUSTED", "stop")

            code = """
import os, time, fcntl
if os.fork() == 0:
    os.setpgrp()
    lock = open("grandchild", "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    open("ready", "w").close()
time.sleep(15)
"""
            with self.assertRaises(B3DError):
                m19linux._run([sys.executable, "-c", code], folder, limit, folder / "build.log")
            self.assertTrue(ready.is_file())
            with lock.open() as stream:
                deadline = time.monotonic() + 2
                while True:
                    try:
                        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() > deadline:
                            self.fail("grandchild still holds build lock")
                        time.sleep(.01)
