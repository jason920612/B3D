"""M11-A03 diagnostics. Only local CPU-only test clients are launched."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts import check_m11_shadow_gpu as shadow


CLIENT = """
import json, sys, time
from pathlib import Path
request = json.loads(sys.stdin.buffer.read())
with Path(sys.argv[1]).open('ab') as counter:
    counter.write(b'1')
sys.stderr.buffer.write(b'private diagnostic\\xff\\r\\n')
sys.stderr.buffer.flush()
reply = dict(request_id=request["request_id"], protocol="1.0", success=True, result={"value": 1})
mode = sys.argv[2]
if mode == 'host_rejected':
    reply.update(success=False, error={"code": "EXECUTION_FAILED", "message": str(Path.cwd())})
    del reply['result']
elif mode == 'request_mismatch':
    reply['request_id'] = 'unrelated'
elif mode == 'invalid_envelope':
    del reply['result']
if mode in ('invalid_output', 'timeout'):
    sys.stdout.buffer.write(b'partial\\xff')
elif mode != 'empty_output':
    sys.stdout.buffer.write(json.dumps(reply).encode() + b'\\r\\n')
sys.stdout.buffer.flush()
if mode == 'timeout':
    time.sleep(30)
sys.exit(7 if mode in ('host_rejected','nonzero_exit') else 0)
"""


class ShadowDiagnostics(unittest.TestCase):
    def setUp(self):
        ctx = tempfile.TemporaryDirectory()
        self.addCleanup(ctx.cleanup)
        self.root = Path(ctx.name)
        self.request = dict(protocol="1.0", operation="game.render.capture",
                            request_id="game_diagnostic", parameters={"views": []})

    def invoke(self, mode):
        count = self.root / (mode + ".count")
        cmd = [sys.executable, "-I", "-B", "-c", CLIENT, str(count), mode]
        if mode == "launch_failed":
            cmd = [self.root / "private-missing.exe"]
        if mode == "ok":
            result, key = shadow.invoke_client(cmd, self.root, mode, self.request)
            self.assertEqual((result, key), ({"value": 1}, self.request["request_id"]))
        else:
            with self.assertRaises(shadow.ClientFailure) as failed:
                shadow.invoke_client(cmd, self.root, mode, self.request, 2 if mode == "timeout" else 10)
            for private in [str(self.root), str(Path.cwd()), "private", "partial", "EXECUTION_FAILED"]:
                self.assertNotIn(private, str(failed.exception))
        folder = self.root / "diagnostics" / mode
        stats = json.loads((folder / "process.json").read_bytes())
        self.assertEqual(stats["status"], mode)
        self.assertEqual(json.loads((folder / "stdin.json").read_bytes()), self.request)
        for name in ("stdin.json", "stdout.bin", "stderr.bin"):
            raw = (folder / name).read_bytes()
            self.assertEqual(stats["streams"][name], {"bytes": len(raw), "sha256": shadow.digest(raw)})
        if mode == "launch_failed":
            self.assertIsNone(stats["returncode"])
            self.assertIn("os_error", stats)
            return
        self.assertEqual(count.read_bytes(), b"1")
        self.assertEqual((folder / "stderr.bin").read_bytes(), b"private diagnostic\xff\r\n")
        stdout = (folder / "stdout.bin").read_bytes()
        if mode in ("timeout", "invalid_output"):
            self.assertEqual(stdout, b"partial\xff")
        elif mode == "empty_output":
            self.assertEqual(stdout, b"")
        else:
            self.assertTrue(stdout.endswith(b"\r\n"))
            self.assertEqual(json.loads((self.root / (mode + ".json")).read_bytes()),
                             [self.request, json.loads(stdout)])
        if mode == "timeout":
            self.assertNotEqual(stats["returncode"], 0)
        else:
            self.assertEqual(stats["returncode"], 7 if mode in ("host_rejected", "nonzero_exit") else 0)

    def test_success_and_protocol_or_transport_failures(self):
        for mode in ("ok", "host_rejected", "nonzero_exit", "invalid_output", "empty_output",
                     "invalid_envelope", "request_mismatch", "launch_failed", "timeout"):
            with self.subTest(mode=mode):
                self.invoke(mode)

    def test_cli_failure_retains_diagnostics_without_printing_paths(self):
        out = self.root / "private-check"
        child = subprocess.run([sys.executable, "-B", shadow.__file__, "--root", out,
                                "--exe", self.root / "private-missing.exe"], capture_output=True)
        self.assertNotEqual(child.returncode, 0)
        self.assertNotIn(b"private", child.stdout + child.stderr)
        self.assertIn(b"launch_failed", child.stderr)
        self.assertTrue((out / "diagnostics/cascade/process.json").exists())
        self.assertFalse((out / "result.json").exists())


if __name__ == "__main__":
    unittest.main()
