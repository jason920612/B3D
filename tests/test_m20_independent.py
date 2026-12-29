"""Synthetic protocol fixtures only. No field enrollment, real account or release is changed."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts import m20_independent as field
from scripts import m20_field_native as native

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
except ImportError:
    Ed25519PrivateKey = None


def save(path, data):
    body = field.m20.encode(data)
    path.write_bytes(body)
    return sha256(body).hexdigest()


def public(key):
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


@unittest.skipIf(Ed25519PrivateKey is None, "Requires cryptography for field roles")
class FieldContracts(unittest.TestCase):
    def at(self, seconds):
        t = self.anchor - timedelta(seconds=seconds)
        return t.isoformat(timespec="seconds").replace("+00:00", "Z")

    def setUp(self):
        self.anchor = datetime.now(timezone.utc)
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.folder = self.base/"operator"
        self.raw = self.folder/"host/evidence"
        self.raw.mkdir(parents=True)
        self.store = self.base/"controller"
        self.platform = "linux-x64"
        self.key = Ed25519PrivateKey.generate()
        self.reviewer = Ed25519PrivateKey.generate()
        self.host = dict(schema="b3d.machine.1", platform=self.platform, environment="unknown",
                         shared_host=None, clean_host_verified=False,
                         os=dict(arch="x86_64", name="fixture-linux", version="1", kernel="1"),
                         cpu=dict(model="synthetic", logical_processors=1, instructions=["sse2"]),
                         memory=dict(total_bytes=2**30), storage=dict(total_bytes=1000, available_bytes=500,
                                                                    filesystem="synthetic"),
                         gpu=dict(hardware_backend_verified=False, adapters=[], vulkan_loader=False,
                                  d3d12_loader=False, render_node_access=False),
                         tools=dict(bash="1"), libraries={"libc": dict(version="1", sha256="c"*64)})
        self.policy = dict(schema="b3d.field-policy.1", reviewer_public_key=public(self.reviewer),
                           excluded_identities=["e"*64], machines={"test":dict(platform=self.platform,
                               runner_public_key=public(self.key), identity_sha256=field.identity(self.host))})
        self.policy_path = self.base/"policy.json"
        self.policy_pin = save(self.policy_path, self.policy)
        field.load_policy(self.policy_path, self.policy_pin)
        self.index = dict(packages=[], compatibility=dict(network=dict(simulation_digest="sample")),
                          external_distribution=False)
        for prod, plat in field.m20.MATRIX:
            ext = ".zip" if plat == "windows-x64" else ".tar.gz"
            self.index["packages"].append(dict(product=prod, platform=plat, filename=f"b3d-{prod}-{plat}{ext}",
                                               manifest_digest="f"*64, artifact_id="b"*64, build_id="test"))
        self.index["release_id"] = field.m20.digest(self.index)
        self.index_file = self.base/"packages/index.json"
        self.index_file.parent.mkdir()
        self.index_pin = save(self.index_file, self.index)
        self.host.update(release_id=self.index["release_id"], index_sha256=self.index_pin)
        self.issue()
        # Bundle identity is covered separately by the real delivery verification suite.
        for target in ("scripts.m20_independent.m20.archive.verify", "scripts.m20_field_native.inspect"):
            mock = patch(target, return_value=({}, "test-proof"))
            mock.start()
            self.addCleanup(mock.stop)
        self.collect()

    def issue(self):
        with patch.object(field, "stamp", return_value=self.at(90)):
            self.req = field.issue(self.store, self.policy, self.policy_pin, self.index,
                                   self.index_pin, "test", "server", 1)

    def collect(self):
        run = {k:self.req[k] for k in ("challenge", "alias", "mode", "platform", "release_id", "index_sha256")}
        (self.raw/"result.json").write_bytes(b"synthetic")
        entry = sha256(b"synthetic").hexdigest() + "  result.json\n"
        (self.raw/"SHA256SUMS").write_bytes(entry.encode())
        run.update(schema="b3d.field.1", graphics=False, started_at=self.at(60), finished_at=self.at(30),
                   host_checksums_sha256=sha256(entry.encode()).hexdigest(),
                   before_sha256=save(self.folder/"before.json", dict(self.host, measured_at=self.at(55))),
                   after_sha256=save(self.folder/"after.json", dict(self.host, measured_at=self.at(35))))
        self.run = run
        self.sign()

    def sign(self, **kwargs):
        digest = save(self.folder/"run.json", self.run)
        (self.folder/"run.sig").write_bytes(self.key.sign((self.folder/"run.json").read_bytes()))
        review = dict(schema="b3d.field-review.1", decision="approve", reviewed_at=self.at(10),
                      request_digest=field.m20.digest(self.req), challenge=self.req["challenge"], run_sha256=digest,
                      confirmations={k:True for k in self.req["confirmations"]})
        review.update(kwargs)
        save(self.folder/"review.json", review)
        (self.folder/"review.sig").write_bytes(self.reviewer.sign((self.folder/"review.json").read_bytes()))

    def admit(self):
        return field.admit(self.store, self.policy, self.policy_pin, self.index_file, self.index, self.folder)

    def matrix(self, on_producer=False):
        for folder in ("host-linux", "host-server-linux"):
            p = self.base/folder
            p.mkdir(exist_ok=True)
            save(p/"inspect.json", dict(result=dict(authority_epoch="local")))
        report = dict(checks=dict(inventory_valid=True, required_cells=8, hardware_graphics_observed=0,
                                  required_graphics=6), hardware_graphics_gaps=[],
                      clean_host_verified=False, stable=False, external_distribution=False,
                      release_id=self.index["release_id"], index_sha256=self.index_pin, blockers=[],
                      items=[dict(product=p, platform=s, artifact_id="b"*64, blockers=[],
                                  local_evidence="local", independent_machine="unverified")
                             for p, s in field.m20.MATRIX])
        machines = {}
        if on_producer:
            report["inventories"] = {self.platform: {"status": "measured"}}
            machines[self.platform] = (self.folder/"before.json", self.run["before_sha256"])
        field.attach(report, self.base, machines, (self.store, self.policy_path, self.policy_pin))
        self.assertFalse(report["clean_host_verified"] or report["stable"] or report["external_distribution"])
        return report

    def test_authorized_session_rechecked_and_replay_rejected(self):
        req = field.review_template(self.store, self.policy, self.policy_pin, self.index_file, self.index, self.folder)
        self.assertEqual(req["decision"], "pending")
        self.assertFalse(any(req["confirmations"].values()))
        receipt = self.admit()
        self.assertEqual(self.matrix()["checks"]["independent_cells"], 1)
        with self.assertRaisesRegex(ValueError, "field_challenge_consumed"):
            self.admit()
        (self.store/receipt["challenge"]/"host/evidence/result.json").write_bytes(b"changed")
        report = self.matrix()
        self.assertEqual(report["checks"]["independent_cells"], 0)
        self.assertEqual(report["checks"]["independent_invalid"], 1)
        self.assertIn("field_invalid:linux-x64/server", report["blockers"])

    def test_competing_imports_and_rewrapped_run(self):
        def apply(_):
            try:
                self.admit()
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(apply, range(2))), 1)
        self.issue()
        self.collect()
        with self.assertRaisesRegex(ValueError, "field_replay"):
            self.admit()

    def test_one_key_cannot_hold_both_roles(self):
        policy = dict(self.policy, reviewer_public_key=public(self.key))
        pin = save(self.policy_path, policy)
        with self.assertRaisesRegex(ValueError, "field_distinct_keys"):
            field.load_policy(self.policy_path, pin)

    def test_producer_rejected_even_when_policy_exclusion_is_incomplete(self):
        self.admit()
        report = self.matrix(on_producer=True)
        self.assertEqual(report["checks"]["independent_cells"], 0)
        row, = [item for item in report["items"] if item["product"] == "server"
                and item["platform"] == self.platform]
        self.assertEqual(row["independent_issues"], ["field_shared_profile"])

    def test_wrong_signature_or_missing_review(self):
        (self.folder/"review.sig").write_bytes(self.key.sign((self.folder/"review.json").read_bytes()))
        with self.assertRaisesRegex(ValueError, "field_signature"):
            self.admit()
        self.sign(confirmations={})
        with self.assertRaisesRegex(ValueError, "field_review_scope"):
            self.admit()
        self.sign(decision="pending")
        with self.assertRaisesRegex(ValueError, "field_review_binding"):
            self.admit()

    def test_local_profile_or_environment_drift_rejected(self):
        self.policy["excluded_identities"].append(field.identity(self.host))
        pin = save(self.policy_path, self.policy)
        with self.assertRaisesRegex(ValueError, "field_machine_policy"):
            field.load_policy(self.policy_path, pin)
        for change, reason in ((dict(shared_host=True), "field_not_independent"),
                               (dict(memory={"total_bytes":1024}), "field_profile"),
                               (dict(tools={"bash":"changed"}), "field_host_drift"),
                               (dict(measured_at=self.at(180)), "field_run_interval")):
            host = dict(self.host, measured_at=self.at(35))
            host.update(change)
            self.run["after_sha256"] = save(self.folder/"after.json", host)
            self.sign()
            with self.subTest(error=reason), self.assertRaisesRegex(ValueError, reason):
                self.admit()

    def test_cross_product_and_unsigned_file_rejected(self):
        self.run["mode"] = "sdk"
        self.sign()
        with self.assertRaisesRegex(ValueError, "field_binding"):
            self.admit()
        self.collect()
        (self.raw/"extra.tmp").write_bytes(b"extra")
        with self.assertRaisesRegex(ValueError, "field_unexpected_member"):
            self.admit()

    def test_unissued_nonce_and_expired_window(self):
        self.run["challenge"] = "3"*64
        self.sign()
        with self.assertRaisesRegex(ValueError, "field_not_issued"):
            self.admit()
        self.collect()
        self.run["finished_at"] = self.at(100)
        self.sign()
        with self.assertRaisesRegex(ValueError, "field_run_interval"):
            self.admit()


class FieldNegativeControls(unittest.TestCase):
    """Restricted to pinned locally captured samples. No registration or signing."""

    def test_real_seawall_servers_not_independent(self):
        samples = {
            "field-seawall-win-server-a4e7d360": "27111bd73a910b9d116963b953ee82735a3ef292fb3e8eeb321a01ecdce35036",
            "field-seawall-linux-server-bb2ac7cd": "14fef7a95fc49df766b04a97866abe5d6a3bf21d668d9e01b7220474d3d3b12a",
        }
        self.check_native("server", samples)

    def test_real_seawall_players_not_independent(self):
        samples = {
            "field-seawall-win-player-25e3dcb4": "40b622fc9aae39602f0d5abd0fe641e929dbf5771bb623d925b8689d683b5fa2",
            "field-seawall-linux-player-6d97f8f1": "1e81c43e80833ad16576bb1a171c4480cf8dc17b52c548fade06a3e0887c9f57",
        }
        self.check_native("player", samples)

    def check_native(self, product, samples):
        base = Path(__file__).resolve().parents[1]/".runtime/m20"
        index = base/"seawall/packages/index.json"
        if not index.exists() or not all((base/name/"run.json").exists() for name in samples):
            self.skipTest(f"Requires both local Seawall {product} samples")
        for name, pin in samples.items():
            with self.subTest(name=name):
                folder = base/name
                _, run = field.pin_file(folder/"run.json", pin)
                package_index = field.read_index(index, run["index_sha256"])
                self.assertEqual(run["mode"], product)
                request = {**field.package(package_index, product, run["platform"]), **run}
                root = folder/"host/evidence"
                hashes = field.verify_raw(root, run["host_checksums_sha256"])
                if product == "player" and run["platform"] == "linux-x64":
                    with self.assertRaisesRegex(ValueError, "field_vulkan"):
                        native.inspect(root, request, hashes, package_index)
                else:
                    routes, proof = native.inspect(root, request, hashes, package_index)
                    self.assertEqual(set(routes), {"d3d12", "vulkan"} if product == "player" else set())
                    self.assertRegex(proof, "^[0-9a-f]{64}$")
                reason = "field_challenge_response" if product == "server" else "field_commands"
                with self.assertRaisesRegex(ValueError, reason):
                    native.inspect(root, dict(request, challenge="0"*64), hashes, package_index)
                with self.assertRaisesRegex(ValueError, "field_not_independent"):
                    field.check_machine(folder, run, request, {})


if __name__ == "__main__":
    unittest.main()
