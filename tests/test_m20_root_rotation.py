"""M20 信任根輪替。測試只使用程序內生成的金鑰和臨時回送倉庫。"""
from datetime import datetime, timedelta, timezone
from functools import partial
from hashlib import sha256
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest

from b3d import B3DError
from b3d.m20_trust import resolve

try:
    from securesystemslib.signer import CryptoSigner
    from tuf.api.metadata import Metadata, MetaFile, Root, Snapshot, TargetFile, Targets, Timestamp
except ImportError:
    CryptoSigner = None


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        super().do_GET()


def root_generation(version, expires, prior=None):
    root = Metadata(Root(version=version, expires=expires, consistent_snapshot=True))
    signers = {role: CryptoSigner.generate_ed25519() for role in root.signed.roles}
    for role, signer in signers.items():
        root.signed.add_key(signer.public_key, role)
    root.sign(signers["root"])
    self_signed = root.to_bytes()
    if prior:
        root.sign(prior["root"], append=True)
    return signers, root.to_bytes(), self_signed


def repository(folder, version, expires, signers, roots):
    metadata = folder/"metadata"
    targets = folder/"targets"
    metadata.mkdir(parents=True)
    targets.mkdir()
    for number, raw in roots.items():
        (metadata/f"{number}.root.json").write_bytes(raw)

    # This fixture exercises resolution only. The tiny target is never installed.
    name = "b3d-player-windows-x64.zip"
    data = f"rotation fixture {version}".encode()
    row = dict(product="player", platform="windows-x64", filename=name, size=len(data),
               artifact_id=sha256(data).hexdigest())
    index = dict(packages=[row])
    canonical = json.dumps(index, sort_keys=True, separators=(",", ":")).encode()
    index["release_id"] = sha256(canonical).hexdigest()
    entries = {}
    for filename, contents in [(name, data), ("index.json", json.dumps(index).encode())]:
        target = TargetFile.from_data(filename, contents, ["sha256"])
        entries[filename] = target
        (targets/target.get_prefixed_paths()[0]).write_bytes(contents)

    def publish(role, signed):
        envelope = Metadata(signed)
        envelope.sign(signers[role])
        raw = envelope.to_bytes()
        prefix = "" if role == "timestamp" else f"{version}."
        (metadata/f"{prefix}{role}.json").write_bytes(raw)
        return MetaFile.from_data(version, raw, ["sha256"])

    refs = publish("targets", Targets(version=version, expires=expires, targets=entries))
    snapshot = publish("snapshot", Snapshot(version=version, expires=expires, meta={"targets.json": refs}))
    publish("timestamp", Timestamp(version=version, expires=expires, snapshot_meta=snapshot))
    return index["release_id"]


@unittest.skipUnless(CryptoSigner, "需要 python-tuf 及測試簽署相依套件。")
class RootRotation(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.state = base/"state"
        self.root = base/"initial.root.json"
        public = base/"repositories"
        expires = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=1)
        keys1, first, _ = root_generation(1, expires)
        keys2, second, _ = root_generation(2, expires, keys1)
        keys3, third, new_only = root_generation(3, expires, keys2)
        self.root.write_bytes(first)
        self.pin = sha256(first).hexdigest()
        self.roots = {1: first, 2: second, 3: third}
        self.ids = {}
        for repo, version, keys, roots in (
                ("start", 1, keys1, {}),
                ("second", 2, keys2, {2: second}),
                ("both", 3, keys3, {2: second, 3: third}),
                ("missing-prior", 3, keys3, {3: new_only}),
                ("third", 3, keys3, {3: third}),
                ("mirror", 4, keys3, {})):
            self.ids[repo] = repository(public/repo, version, expires, keys, roots)
        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(public)))
        self.addCleanup(server.server_close)
        self.requests = server.requests = []
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/"

    def fetch(self, repo):
        return resolve(self.url+repo, self.root, self.pin, self.state, "player", "windows-x64")

    def accept(self, repo, root, version):
        path, digest, _, _, info = self.fetch(repo)
        self.assertEqual(info["root_sha256"], self.pin)
        self.assertEqual(info["versions"], dict(root=root, timestamp=version, snapshot=version, targets=version))
        self.assertEqual(info["release_id"], self.ids[repo])
        self.assertEqual(sha256(path.read_bytes()).hexdigest(), digest)
        checkpoint = json.loads((self.state/"trust.json").read_bytes())
        self.assertEqual(checkpoint, dict(root_sha256=self.pin, versions=info["versions"]))
        for n in range(1, root+1):
            cached = self.state/"metadata"/"root_history"/f"{n}.root.json"
            self.assertEqual(cached.read_bytes(), self.roots[n])

    def test_two_rotations_and_followup_mirror(self):
        self.accept("start", 1, 1)
        self.accept("both", 3, 3)
        self.assertLess(self.requests.index("/both/metadata/2.root.json"),
                        self.requests.index("/both/metadata/3.root.json"))
        self.accept("mirror", 3, 4)
        # The mirror has no historical roots. The same pin and cached chain must be used.
        self.assertIn("/mirror/metadata/4.root.json", self.requests)
        self.assertNotIn("/mirror/metadata/2.root.json", self.requests)
        self.assertNotIn("/mirror/metadata/3.root.json", self.requests)
        with self.assertRaises(B3DError) as rejected:
            self.fetch("both")
        self.assertEqual(rejected.exception.code, "PERMISSION_DENIED")
        self.accept("mirror", 3, 4)

    def test_new_root_cannot_authorize_itself(self):
        self.accept("start", 1, 1)
        self.accept("second", 2, 2)
        checkpoint = (self.state/"trust.json").read_bytes()
        indexes = set((self.state/"indexes").iterdir())
        with self.assertRaises(B3DError) as rejected:
            self.fetch("missing-prior")
        self.assertEqual(rejected.exception.code, "PERMISSION_DENIED")
        self.assertEqual(rejected.exception.details["reason"], "UnsignedMetadataError")
        self.assertIn("/missing-prior/metadata/3.root.json", self.requests)
        self.assertNotIn("/missing-prior/metadata/timestamp.json", self.requests)
        self.assertEqual((self.state/"trust.json").read_bytes(), checkpoint)
        self.assertEqual(set((self.state/"indexes").iterdir()), indexes)
        self.assertFalse((self.state/"metadata/root_history/3.root.json").exists())
        self.accept("third", 3, 3)
        self.accept("mirror", 3, 4)
