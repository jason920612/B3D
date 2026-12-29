"""全合成的離線簽核契約測試。金鑰僅存於測試程序記憶體。"""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from b3d import B3DError, m20, m20_approval as approval

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
except ImportError:
    Ed25519PrivateKey = None


def _stamp(offset):
    return (datetime.now(timezone.utc) + timedelta(seconds=offset)).strftime("%Y-%m-%dT%H:%M:%SZ")


def synthetic(root, *, policy_sha256="1"*64, manifest_sha256="2"*64):
    """供控制端測試在 TemporaryDirectory 中建立一次性合成材料。"""
    if Ed25519PrivateKey is None:
        raise unittest.SkipTest("需 cryptography 測試相依。")
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    keys = {role: Ed25519PrivateKey.generate() for role in ("rights", "package", "transaction")}
    material = dict(schema="b3d.stable.trust.1", valid_from=_stamp(-7200), expires_at=_stamp(7200),
                    policy_sha256=policy_sha256, manifest_sha256=manifest_sha256,
                    public_keys={k: v.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
                                 for k, v in keys.items()})
    path = root / "synthetic-trust.json"
    with path.open("xb") as f:
        f.write(m20.encode(material))
    pin = m20.digest(material)

    def sign(subject, approval_dir, *, amend=None):
        if subject["conditions"]["trust_sha256"] != pin:
            raise AssertionError("fixture trust")
        dest = Path(approval_dir)
        dest.mkdir(parents=True, exist_ok=True)
        chain = {}
        for role, decision in (("rights", "rights_cleared"), ("package", "package_verified"),
                               ("transaction", "transaction_authorized")):
            doc = dict(schema="b3d.stable.approval.1", role=role, decision=decision,
                       issued_at=_stamp(-60), expires_at=_stamp(3600),
                       subject=json.loads(m20.encode(subject)), prior=chain.copy())
            if amend:
                amend(doc)
            raw = m20.encode(doc)
            with (dest / (role + ".json")).open("xb") as f:
                f.write(raw)
            with (dest / (role + ".sig")).open("xb") as f:
                f.write(keys[role].sign(raw))
            chain[role + "_sha256"] = m20.digest(raw)

    return path, pin, sign


class Approval(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path, self.pin, self.sign = synthetic(self.root)
        self.folder = self.root / "proof"
        self.scope = dict(workspace_id="synthetic", branch="main", targets=["a", "b"], channel="stable")
        self.conditions = dict(operation="promote", expected_generation=0, expected_release_id=None,
                               reason="test only", trust_sha256=self.pin, qualification_sha256="3"*64,
                               policy_sha256="1"*64, manifest_sha256="2"*64)
        self.subject = self.make()

    def make(self, **changes):
        return approval.make_subject(**dict(dict(scope=self.scope, conditions=self.conditions,
                                                release_id="a"*64, index_sha256="b"*64), **changes))

    def verify(self, **changes):
        return approval.verify_approvals(**dict(dict(subject=self.subject, trust_path=self.path,
                                                      trust_sha256=self.pin, approval_dir=self.folder), **changes))

    def denied(self, fn, *args, **kwargs):
        with self.assertRaises(B3DError) as raised:
            fn(*args, **kwargs)
        self.assertEqual(raised.exception.code, "PERMISSION_DENIED")

    def test_complete_chain_and_pins(self):
        self.assertEqual(approval.trust_pins(trust_path=self.path, trust_sha256=self.pin),
                         {"policy_sha256": "1"*64, "manifest_sha256": "2"*64})
        self.sign(self.subject, self.folder)
        result = self.verify()
        self.assertEqual(result["transaction_id"], self.subject["transaction_id"])
        for role in ("rights", "package", "transaction"):
            self.assertEqual(result[role+"_sha256"], m20.file_digest(self.folder/(role+".json")))

    def test_missing_or_supplied_trust(self):
        self.denied(approval.trust_pins)
        self.denied(approval.verify_approvals)
        self.denied(self.verify)
        self.sign(self.subject, self.folder)
        self.denied(self.verify, trust_sha256="c"*64)
        self.denied(self.verify, trust_path=None)
        self.denied(self.verify, subject=dict(self.subject, trust_path="other"))
        (self.folder/"trust.json").write_bytes(self.path.read_bytes())
        self.denied(self.verify)

    def test_role_separation(self):
        root = json.loads(self.path.read_bytes())
        root["public_keys"]["package"] = root["public_keys"]["rights"]
        self.path.write_bytes(m20.encode(root))
        self.denied(approval.trust_pins, trust_path=self.path, trust_sha256=m20.digest(root))

    def test_invalid_trust_even_when_digest_matches(self):
        raw = self.path.read_bytes()
        expired = dict(json.loads(raw), expires_at=_stamp(-20))
        for data in (raw + b"\n", b'{"schema":"anything",' + raw[1:],
                     m20.encode(expired), b"\xff", b"[" * 2000):
            self.path.write_bytes(data)
            self.denied(approval.trust_pins, trust_path=self.path, trust_sha256=m20.digest(data))

    def test_signed_wrong_body_type(self):
        def change_type(doc):
            doc["subject"]["conditions"]["expected_generation"] = False

        self.sign(self.subject, self.folder, amend=change_type)
        self.denied(self.verify)

    def test_valid_rollback_and_snapshot(self):
        self.conditions.update(operation="rollback", expected_generation=7, expected_release_id="e"*64)
        rollback = self.make()
        self.sign(rollback, self.folder)
        self.scope["targets"].append("c")
        self.conditions["operation"] = "promote"
        self.assertEqual(self.verify(subject=rollback)["transaction_id"], rollback["transaction_id"])
        self.denied(self.verify, subject=self.make())

    def test_signatures_and_missing_role(self):
        self.sign(self.subject, self.folder)
        a, b = self.folder/"rights.sig", self.folder/"package.sig"
        original = a.read_bytes()
        for value in (b.read_bytes(), original[:-1], original+b"x"):
            a.write_bytes(value)
            self.denied(self.verify)
        a.write_bytes(original)
        self.verify()
        (self.folder/"transaction.sig").unlink()
        self.denied(self.verify)

    def test_full_subject_binding(self):
        self.sign(self.subject, self.folder)
        for changes in (dict(index_sha256="c"*64), dict(release_id="d"*64),
                        dict(scope=dict(self.scope, workspace_id="elsewhere")),
                        dict(scope=dict(self.scope, branch="archive")), dict(scope=dict(self.scope, targets=["b"])),
                        dict(conditions=dict(self.conditions, reason="different")),
                        dict(conditions=dict(self.conditions, expected_generation=1, expected_release_id="e"*64,
                                             operation="rollback")),
                        dict(conditions=dict(self.conditions, qualification_sha256="f"*64))):
            with self.subTest(changes=changes):
                self.denied(self.verify, subject=self.make(**changes))
        self.denied(self.verify, subject=dict(self.subject, transaction_id="a"*64))

    def test_signed_but_wrong_policy(self):
        for key in ("policy_sha256", "manifest_sha256"):
            subject = self.make(conditions=dict(self.conditions, **{key: "c"*64}))
            folder = self.root/key
            self.sign(subject, folder)
            self.denied(self.verify, subject=subject, approval_dir=folder)

    def test_signed_but_invalid_decisions(self):
        for i, (role, changes) in enumerate((
                ("rights", {"decision": "pending"}), ("transaction", {"prior": {}}),
                ("package", {"role": "rights"}), ("package", {"expires_at": _stamp(-1)}),
                ("transaction", {"issued_at": _stamp(600)}), ("rights", {"issued_at": _stamp(-9000)}),
                ("rights", {"expires_at": _stamp(9000)}), ("transaction", {"extra": "untrusted"}))):
            folder = self.root/str(i)
            self.sign(self.subject, folder, amend=lambda doc: doc.update(changes) if doc["role"] == role else None)
            with self.subTest(changes=changes):
                self.denied(self.verify, approval_dir=folder)

    def test_shape_and_types(self):
        for scope in (dict(self.scope, targets=[]), dict(self.scope, targets=["b", "a"]),
                      dict(self.scope, targets=["a", "a"]), dict(self.scope, channel="preview")):
            self.denied(self.make, scope=scope)
        for changes in (dict(expected_generation=False), dict(expected_generation=1),
                        dict(operation="rollback"), dict(reason=" "), dict(trust_path="other")):
            self.denied(self.make, conditions=dict(self.conditions, **changes))


if __name__ == "__main__":
    unittest.main()
