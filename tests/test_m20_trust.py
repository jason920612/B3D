"""隔離金鑰與 loopback TUF 伺服器，僅讀取本機三份候選。"""
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import threading
import unittest
from urllib.parse import urlsplit

from b3d import B3DError
from b3d.m20_trust import resolve

try:
    from scripts.m20_tuf_fixture import create_fixture, BASE, RELEASES
except ImportError:
    create_fixture = None


class Local(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/redirect/"):
            self.send_response(302)
            self.send_header("Location", self.path.replace("/redirect/", "/beacon/"))
            self.end_headers()
        else:
            super().do_GET()


@unittest.skipUnless(create_fixture and all((BASE/repo/"packages/index.json").is_file() for repo in RELEASES),
                     "需 python-tuf、簽署測試相依及本機候選。")
class Trust(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = create_fixture(mismatches=True)
        cls.base = Path(fixture["path"])
        cls.addClassCleanup(shutil.rmtree, cls.base)
        cls.root = Path(fixture["root"])
        cls.pin = sha256(cls.root.read_bytes()).hexdigest()
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Local, directory=str(cls.base)))
        cls.addClassCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)
        cls.url = f"http://127.0.0.1:{server.server_port}/"

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)/"trust"

    def fetch(self, repo, pin=None, product="player", platform="windows-x64"):
        return resolve(self.url+repo, self.root, pin or self.pin, self.state, product, platform)

    def denied(self, repo, pin=None):
        with self.assertRaises(B3DError) as exc:
            self.fetch(repo, pin=pin)
        self.assertEqual(exc.exception.code, "PERMISSION_DENIED", exc.exception.details)

    def test_pinned_update_reuse_and_rollback(self):
        for n, repo in enumerate(RELEASES, 1):
            path, digest, row, url, info = self.fetch(repo)
            self.assertEqual(info["versions"], dict(root=1, timestamp=n, snapshot=n, targets=n))
            self.assertEqual(path, self.state/"indexes"/digest/"index.json")
            self.assertEqual(sha256(path.read_bytes()).hexdigest(), digest)
            remote = self.base/urlsplit(url).path.lstrip("/")
            self.assertEqual(remote.stat().st_size, row["size"])
            self.assertEqual(sha256(remote.read_bytes()).hexdigest(), row["artifact_id"])
            self.assertEqual(remote.name, row["artifact_id"]+"."+row["filename"])
            original = path.stat().st_mtime_ns
            self.assertEqual(self.fetch(repo)[0], path)
            self.assertEqual(path.stat().st_mtime_ns, original)
        self.denied("graphics")
        self.assertEqual(self.fetch("beacon", product="sdk", platform="linux-x64")[2]["product"], "sdk")
        self.assertEqual(len(list((self.state/"indexes").iterdir())), 3)

    def test_invalid_root_and_metadata(self):
        self.denied("beacon", "0"*64)
        self.assertFalse(self.state.exists())
        for repo in ("redirect", "unsigned", "invalid", "expired"):
            with self.subTest(repository=repo):
                self.denied(repo)
        self.assertFalse((self.state/"indexes").exists())

    def test_state_and_target_changed(self):
        path = self.fetch("beacon")[0]
        path.write_bytes(b"wrong")
        self.denied("beacon")
        (self.state/"metadata/timestamp.json").unlink()
        self.denied("graphics")

    def test_index_length_changed(self):
        folder = self.base/"wrong-index"
        shutil.copytree(self.base/"beacon"/"metadata", folder/"metadata")
        (folder/"targets").mkdir()
        original = next((self.base/"beacon"/"targets").glob("*.index.json"))
        (folder/"targets"/original.name).write_bytes(original.read_bytes()+b" ")
        self.denied("wrong-index")

    def test_signed_target_differs_from_index(self):
        for repo in ("wrong_size", "wrong_digest"):
            with self.subTest(repository=repo):
                self.state = self.state.parent/repo
                with self.assertRaises(B3DError) as exc:
                    self.fetch(repo)
                self.assertEqual(exc.exception.code, "PERMISSION_DENIED")
                self.assertEqual(exc.exception.details["reason"], "package_target")
                self.assertFalse(list(self.state.rglob("index.json")))


class Arguments(unittest.TestCase):
    def test_transport_rejected_before_network(self):
        for repo in ("http://192.0.2.1", "http://example.com", "file:///repo",
                     "https://user@example.org", "https://example.org/repo?key=test"):
            with self.subTest(repo=repo), self.assertRaises(B3DError):
                resolve(repo, Path("unused"), "a"*64, Path("unused"), "player", "windows-x64")
