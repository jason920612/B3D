"""A02 隔離回環與合成簽核測試。絕不寫入外機登記庫。"""
from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import secrets
import shutil
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from b3d import m20
from scripts import m20_field_network as network, m20_pair_capture as capture
from scripts.m20_independent import stamp


def rehearse(folder):
    suffix = ".exe" if os.name == "nt" else ""
    server, client = [folder/("b3d-"+name+suffix) for name in ("server", "client")]
    with TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        server, client = [shutil.copy2(exe, root/exe.name) for exe in (server, client)]
        for name in ("server", "player", "probe"):
            (root/name).mkdir()
        probe = capture._native(server, root/"probe")
        call = lambda verb: probe(dict(operation="game.net."+verb, protocol="1.0", request_id="probe-"+verb,
                                       targets=["probe"], parameters={}))
        try:
            handshake = call("start")["result"]["items"][0]["handshake"]
        finally:
            call("stop")
        challenge = dict(nonce=secrets.token_hex(32), scope=dict(handshake=handshake))
        runs = {k:dict(mode="rehearsal") for k in network.ROLES}
        with ThreadPoolExecutor(1) as pool:
            tasks = []
            def offer(path, address):
                tasks.append(pool.submit(capture._execute, "player", client, root/"player", challenge,
                                         runs["player"], grant=path, endpoint=address))

            original = capture._native
            def wrapped(binary, state, run):
                invoke = original(binary, state, run)
                def guarded(request):
                    if tasks and tasks[0].done() and request["operation"] == "game.net.invite_status":
                        tasks[0].result()
                    return invoke(request)
                return guarded
            with patch.object(capture, "_native", side_effect=wrapped):
                capture._execute("server", server, root/"server", challenge, runs["server"], offer=offer)
                tasks[0].result()
        return challenge, runs


class LocalLink(unittest.TestCase):
    @unittest.skipUnless(os.getenv("B3D_M20_PLAYER_LINK_BUILD"), "需要已核對的原生邀請測試建置")
    def test_loopback_and_tampering(self):
        challenge, runs = rehearse(Path(os.environ["B3D_M20_PLAYER_LINK_BUILD"]).resolve())
        capture._modules(runs["server"]["modules"], "windows-x64" if os.name == "nt" else "linux-x64")
        self.assertEqual(runs["server"]["player_link"], runs["player"]["player_link"])
        self.assertTrue(capture.replay(challenge, runs))
        self.assertNotIn(b'"key":', m20.encode(runs))
        for name in network.ROLES:
            challenge["scope"][name] = dict(identity_sha256=m20.digest(name))
        with self.assertRaisesRegex(ValueError, "pair_rehearsal"):
            capture.validate_pair(challenge, runs)
        same_host = copy.deepcopy(challenge)
        same_host["scope"]["player"]["identity_sha256"] = challenge["scope"]["server"]["identity_sha256"]
        with self.assertRaisesRegex(ValueError, "pair_same_machine"):
            capture.validate_pair(same_host, runs)
        for side, key, name, value in (("player","input1","status","applied"),
                                       ("server","status","rejected_handshakes",0),
                                       ("server","after","tick",12),
                                       ("player","join","connection_id","different")):
            altered = copy.deepcopy(runs)
            altered[side]["trace"][key]["response"]["result"]["items"][0][name] = value
            with self.assertRaises(ValueError):
                capture.replay(challenge, altered)

    def test_loopback_only(self):
        for value in ("localhost:6100", "127.0.0.1:0", "127.0.0.1:65536", "192.0.2.1:1234"):
            with self.assertRaises(ValueError):
                capture._endpoint(value)
        self.assertEqual(capture._endpoint("127.0.0.1:9000"), "127.0.0.1:9000")

    def test_original_packages_and_latest_receipts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root/"src"
            src.mkdir()
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            db.execute("CREATE TABLE receipts(nonce,proof,run_sha,review_sha)")
            index = dict(release_id="a"*64, plan_id="b"*64, compatibility=dict(network={}), packages=[])
            requests, receipts, policy = {}, [], dict(machines={}, excluded_identities=[])
            for role in network.ROLES:
                for platform in network.PLATFORMS:
                    label = role+"-"+platform
                    win = platform == "windows-x64"
                    name = ("b3d-server" if role == "server" else "b3d-client") + (".exe" if win else "")
                    (src/name).write_text("synthetic")
                    filename = "b3d-"+label+(".zip" if win else ".tar.gz")
                    row = m20.archive.pack(src, root/filename, role, platform, dict(
                        network={}, lua=False, plan_id=index["plan_id"]))
                    index["packages"].append(dict(row, filename=filename))
                    nonce = m20.digest(label)
                    receipts.append(dict(platform=platform, product=role, artifact_id=row["artifact_id"],
                                         challenge=nonce, proof=m20.digest([label, "proof"]),
                                         run_sha256=m20.digest([label, "run"]), review_sha256=m20.digest([label, "review"])))
                    requests[nonce] = dict(mode=role, platform=platform, release_id=index["release_id"],
                                           policy_sha256="e"*64, alias=label, challenge=nonce,
                                           artifact_id=row["artifact_id"])
                    policy["machines"][label] = dict(platform=platform, identity_sha256=m20.digest(label))
                    db.execute("INSERT INTO receipts VALUES (?,?,?,?)",
                               (nonce, *[receipts[-1][k] for k in ("proof", "run_sha256", "review_sha256")]))
            for req in requests.values():
                req.update(index_sha256=m20.digest(index))
            idx = root/"index.json"
            idx.write_bytes(m20.encode(index))
            def confirmed(folder, *_):
                r, = [r for r in receipts if r["challenge"] == folder.name]
                return r["run_sha256"], r["review_sha256"]
            with patch.object(network.field, "stored_request", side_effect=lambda db, key: requests[key]), \
                    patch.object(network.field, "confirm", side_effect=confirmed):
                def current():
                    return network._originals(db, root, policy, idx, index, receipts)[0]
                bound = current()
                self.assertEqual(len(bound), 4)
                extracted = root/"test-copy"
                extracted.mkdir()
                side = bound["player", "windows-x64" if os.name == "nt" else "linux-x64"]
                scope = network._scope(index, bound, "e"*64, ("windows-x64", side["platform"]))
                exe = capture._source(idx, dict(scope=scope), "player", extracted)
                self.assertEqual(exe.read_text(), "synthetic")
                old = receipts[0]["proof"]
                receipts[0]["proof"] = "f"*64
                with self.assertRaisesRegex(ValueError, "network_original_receipt"):
                    current()
                receipts[0]["proof"] = old
                (root/index["packages"][0]["filename"]).write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    current()


class PairController(unittest.TestCase):
    """Use synthetic test identities only. Never claim physical coverage from these signatures."""
    def setUp(self):
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        except ImportError:
            self.skipTest("需要 cryptography")
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.store = self.root/"store"
        self.store.mkdir()
        self.db = sqlite3.connect(self.store/"field.sqlite3")
        self.addCleanup(self.db.close)
        self.index = dict(release_id=m20.digest("synthetic"), compatibility=dict(network={}))
        self.index_path = self.root/"index.json"
        self.index_path.write_bytes(m20.encode(self.index))
        self.policy = dict(machines={}, excluded_identities=["0"*64])
        self.bound, self.keys = {}, {}
        def key(name):
            self.keys[name] = Ed25519PrivateKey.generate()
            return self.keys[name].public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        self.policy["reviewer_public_key"] = key("review")
        for role in network.ROLES:
            for platform in network.PLATFORMS:
                alias = role + "-" + platform
                side = dict(alias=alias, product=role, platform=platform, identity_sha256=m20.digest(alias),
                            binary_sha256=m20.digest([alias, "synthetic"]))
                self.policy["machines"][alias] = dict(runner_public_key=key(alias),
                                                    identity_sha256=side["identity_sha256"])
                self.bound[role, platform] = side
        self.pin = m20.digest(self.policy)
        self.enterContext(patch.object(network.field, "read_index", return_value=self.index))
        self.enterContext(patch.object(network, "_originals", return_value=(self.bound, self.pin)))
        self.enterContext(patch.object(capture, "validate_pair", side_effect=lambda q, _: q["nonce"]))

    def signed(self, folder, alias, role, doc):
        data = m20.encode(doc)
        (folder/(role+".json")).write_bytes(data)
        (folder/(role+".sig")).write_bytes(self.keys[alias].sign(data))

    def scope(self, pair):
        return network._scope(self.index, self.bound, self.pin, pair)

    def bundle(self, pair):
        folder = self.root/("-".join(pair))
        folder.mkdir()
        started = (datetime.now(timezone.utc)-timedelta(seconds=10)).isoformat().replace("+00:00", "Z")
        with self.db, patch.object(network.field, "stamp", return_value=started):
            challenge = network._issue(self.db, self.scope(pair), 1)
        for role in network.ROLES:
            side = challenge["scope"][role]
            run = dict(schema="b3d.field.pair-run.1", role=role, request_digest=m20.digest(challenge),
                       binary_sha256=side["binary_sha256"], identity_sha256=side["identity_sha256"],
                       started_at=started, finished_at=stamp(), synthetic=True)
            self.signed(folder, side["alias"], role, run)
        review = network._pair(folder, challenge, self.policy, template=True)
        review.update(confirmations=dict.fromkeys(network.CONFIRM, True), decision="approve", reviewed_at=stamp())
        self.signed(folder, "review", "review", review)
        return challenge, folder

    def report(self):
        return network.verify(self.index_path, self.store, self.policy, [])

    def test_signed_four_routes_and_new_challenge(self):
        self.assertFalse(self.report()["verified"])
        for i, pair in enumerate(network.MATRIX):
            challenge, folder = self.bundle(pair)
            with self.db:
                network._admit(self.db, self.store, challenge, self.policy, folder)
            self.assertEqual(self.report()["verified"], i == 3)
        self.assertEqual(len({r["proof"] for r in self.report()["routes"]}), 4)
        signed = self.store/"network"/challenge["nonce"]/"review.sig"
        signature = signed.read_bytes()
        signed.write_bytes(bytes(64))
        self.assertFalse(self.report()["verified"])
        signed.write_bytes(signature)
        self.assertTrue(self.report()["verified"])
        with self.db:
            network._issue(self.db, self.scope(pair), 1)
        self.assertFalse(self.report()["verified"])

    def test_wrong_runner_and_missing_confirmation(self):
        challenge, folder = self.bundle(network.MATRIX[0])
        review = capture.unique((folder/"review.json").read_bytes())
        review["confirmations"]["different_physical_hosts"] = False
        self.signed(folder, "review", "review", review)
        with self.assertRaisesRegex(ValueError, "network_review"):
            network._pair(folder, challenge, self.policy)
        (folder/"player.sig").write_bytes((folder/"server.sig").read_bytes())
        with self.assertRaisesRegex(ValueError, "field_signature"):
            network._pair(folder, challenge, self.policy)
