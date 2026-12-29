"""離線驗證固定管理端信任與三份分權簽核。此模組不簽署、不寫入、不發布。"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat

from . import B3DError, m20


DECISIONS = {"rights": "rights_cleared", "package": "package_verified",
             "transaction": "transaction_authorized"}
PINS = ("policy_sha256", "manifest_sha256")
_HEX = re.compile(r"[0-9a-f]{64}")


def _require(ok, reason):
    if not ok:
        raise B3DError("PERMISSION_DENIED", "穩定版離線簽核未通過。", {"reason": reason})


def _text(value):
    return type(value) is str and value.strip() and all(c.isprintable() for c in value)


def _digest(value):
    return type(value) is str and _HEX.fullmatch(value)


def _keys(value, keys):
    return type(value) is dict and value.keys() == set(keys)


def make_subject(*, release_id, index_sha256, scope, conditions):
    """僅以服務端重算的內容身分、作用範圍與條件建立待審資料。"""
    _require(_digest(release_id) and _digest(index_sha256), "approval_index")
    _require(_keys(scope, ("workspace_id", "branch", "targets", "channel"))
             and _text(scope["workspace_id"]) and _text(scope["branch"])
             and scope["channel"] == "stable", "approval_scope")
    targets = scope["targets"]
    _require(type(targets) is list and targets and all(map(_text, targets))
             and targets == sorted(set(targets)), "approval_targets")
    hashes = (*PINS, "qualification_sha256", "trust_sha256")
    _require(_keys(conditions, (*hashes, "operation", "expected_generation", "expected_release_id", "reason"))
             and conditions["operation"] in ("promote", "rollback") and _text(conditions["reason"])
             and all(_digest(conditions[k]) for k in hashes), "approval_conditions")
    generation, previous = conditions["expected_generation"], conditions["expected_release_id"]
    _require(type(generation) is int and 0 <= generation < 2**63 - 1
             and ((generation == 0 and previous is None and conditions["operation"] == "promote")
                  or (generation > 0 and _digest(previous))), "approval_generation")
    body = dict(schema="b3d.stable.subject.1", release_id=release_id, index_sha256=index_sha256,
                scope=dict(scope, targets=targets.copy()), conditions=conditions.copy())
    return dict(body, transaction_id=m20.digest(body))


def _read(path, limit):
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode) and not _link(info)
             and 0 < info.st_size <= limit, "approval_file")
    with path.open("rb") as stream:
        _require(os.path.samestat(info, os.fstat(stream.fileno())), "approval_changed")
        raw = stream.read(limit + 1)
        _require(len(raw) == info.st_size, "approval_changed")
        return raw


def _link(info):
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


def _path(value):
    path = Path(value).absolute()
    _require(".." not in path.parts and path.resolve(strict=True) == path
             and not _link(path.lstat()), "approval_path")
    return path


def _json(raw):
    data = json.loads(raw.decode("utf-8"))
    # Canonical bytes also reject duplicate keys, alternate encodings and trailing data.
    _require(m20.encode(data) == raw, "approval_encoding")
    return data


def _time(value):
    _require(type(value) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", value), "approval_time")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def _trust(path, pin):
    _require(path and _digest(pin), "approval_unconfigured")
    try:
        raw = _read(_path(path), 16384)
        _require(m20.digest(raw) == pin, "approval_trust_digest")
        root = _json(raw)
        _require(_keys(root, ("schema", "public_keys", *PINS, "valid_from", "expires_at"))
                 and root["schema"] == "b3d.stable.trust.1"
                 and all(_digest(root[k]) for k in PINS), "approval_trust")
        keys = root["public_keys"]
        _require(_keys(keys, DECISIONS) and all(_digest(k) and k != "0"*64 for k in keys.values())
                 and len(set(keys.values())) == len(DECISIONS), "approval_separation")
        _require(_time(root["valid_from"]) <= datetime.now(timezone.utc) < _time(root["expires_at"]),
                 "approval_trust_expired")
        return root
    except (OSError, ValueError, TypeError, RuntimeError, OverflowError):
        _require(False, "approval_trust_invalid")


def trust_pins(*, trust_path=None, trust_sha256=None):
    """讀取管理者固定的實機政策與證據清單摘要。"""
    root = _trust(trust_path, trust_sha256)
    return {k: root[k] for k in PINS}


def _verify(key, signature, body):
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError:
        _require(False, "approval_backend_missing")
    _require(len(signature) == 64, "approval_signature_size")
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(signature, body)
    except (InvalidSignature, ValueError, UnsupportedAlgorithm):
        _require(False, "approval_signature")


def verify_approvals(*, trust_path=None, trust_sha256=None, approval_dir=None, subject=None):
    """全部引數由受信任服務端提供。禁止從 CLI 要求或簽核包取得信任設定。"""
    root = _trust(trust_path, trust_sha256)
    _require(approval_dir and _keys(subject, ("schema", "release_id", "index_sha256", "scope",
                                             "conditions", "transaction_id")), "approval_inputs")
    expected = make_subject(**{k: subject[k] for k in ("release_id", "index_sha256", "scope", "conditions")})
    _require(expected == subject, "approval_subject")
    conditions = expected["conditions"]
    _require(conditions["trust_sha256"] == trust_sha256 and all(conditions[k] == root[k] for k in PINS),
             "approval_policy")
    try:
        folder = _path(approval_dir)
        names = {role + ext for role in DECISIONS for ext in (".json", ".sig")}
        _require({p.name for p in folder.iterdir()} == names, "approval_inventory")
        start, end = _time(root["valid_from"]), _time(root["expires_at"])
        chain = {}
        for role, decision in DECISIONS.items():
            body = _read(folder / (role + ".json"), 1024**2)
            signature = _read(folder / (role + ".sig"), 64)
            _verify(root["public_keys"][role], signature, body)
            data = _json(body)
            _require(_keys(data, ("schema", "role", "decision", "subject", "prior", "issued_at", "expires_at"))
                     and data["schema"] == "b3d.stable.approval.1" and data["role"] == role
                     and data["decision"] == decision and data["prior"] == chain
                     and m20.encode(data["subject"]) == m20.encode(expected), "approval_binding")
            issued, expires = _time(data["issued_at"]), _time(data["expires_at"])
            _require(start <= issued <= datetime.now(timezone.utc) < expires <= _time(root["expires_at"]),
                     "approval_interval")
            start, end = issued, min(end, expires)
            chain[role + "_sha256"] = m20.digest(body)
        _require(start <= datetime.now(timezone.utc) < end, "approval_expired")
        return dict(schema="b3d.approvals.1", transaction_id=expected["transaction_id"],
                    trust_sha256=trust_sha256, expires_at=end.strftime("%Y-%m-%dT%H:%M:%SZ"), **chain)
    except (OSError, ValueError, TypeError, RuntimeError, OverflowError):
        _require(False, "approval_invalid")
