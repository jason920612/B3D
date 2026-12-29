"""M20-A02 雙端實機配對。控制端不啟動遊戲、不接觸網路或私鑰。"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from itertools import product
import json
from pathlib import Path
import secrets
import sqlite3
import sys
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError, m20, m20_evidence
from scripts import m20_independent as field
from scripts.m20_readiness import HEX, PLATFORMS, require


ROLES = ("server", "player")
MATRIX = tuple(product(PLATFORMS, repeat=2))
REF = ("platform", "product", "artifact_id", "challenge", "proof", "run_sha256", "review_sha256")
CONFIRM = ("different_physical_hosts", "observed_live_link", "original_binaries",
           "no_shared_owner_access", "no_display_or_audio_server", "no_server_gpu")
ERRORS = (B3DError, m20_evidence.Issue, ValueError, KeyError, TypeError, AttributeError, IndexError,
          OSError, sqlite3.Error, ImportError, OverflowError, RecursionError)


def _originals(db, store, policy, index_path, index, receipts=None, policy_pin=None):
    """Only the latest admitted machine for each product may participate."""
    latest = {}
    for nonce, proof, run, review in db.execute("SELECT * FROM receipts ORDER BY rowid"):
        request = field.stored_request(db, nonce)
        if request["release_id"] == index["release_id"] and request["mode"] in ROLES:
            latest[request["mode"], request["platform"]] = (request, (proof, run, review))
    require(set(latest) == set(product(ROLES, PLATFORMS)), "network_machine_missing")
    if receipts is not None:
        require(len(receipts) == 4, "network_machine_count")
        selected = {(r["product"], r["platform"]): r for r in receipts}
        require(selected.keys() == latest.keys(), "network_machine_matrix")
    bound = {}
    for key, (request, hashes) in latest.items():
        role, platform = key
        pin = request["policy_sha256"]
        if policy_pin is None:
            policy_pin = pin
        require(pin == policy_pin and HEX.fullmatch(pin), "network_policy")
        machine = policy["machines"][request["alias"]]
        require(machine["platform"] == platform and machine["identity_sha256"] not in
                policy["excluded_identities"], "network_machine")
        folder = store/request["challenge"]
        if receipts is None:
            result = field.inspect_bundle(folder, request, policy, pin, index_path, index)
        else:
            # attach() has just revalidated every original observation. Check the live signatures
            # and registry again to prevent swapping a different enrolled pair into that result.
            result = selected[key]
            require(field.confirm(folder, request, policy, pin) == hashes[1:], "network_original_signatures")
        row = field.package(index, role, platform)
        require((result["proof"], result["run_sha256"], result["review_sha256"]) == hashes
                and result["artifact_id"] == row["artifact_id"] == request["artifact_id"]
                and request["index_sha256"] == m20.digest(index)
                and result["challenge"] == request["challenge"], "network_original_receipt")
        archive = index_path.parent/row["filename"]
        m20.archive._reject_link(archive)
        manifest = m20.archive.verify(archive, row)
        exe = ("b3d-server" if role == "server" else "b3d-client") + (
            ".exe" if platform == "windows-x64" else "")
        binary, = [f["sha256"] for f in manifest["files"] if f["path"] == exe]
        require(manifest["network"] == index["compatibility"]["network"], "network_handshake")
        bound[key] = dict({k: result[k] for k in REF}, alias=request["alias"],
                          identity_sha256=machine["identity_sha256"], binary_sha256=binary)
    for name in ("identity_sha256", "alias", "proof", "challenge", "run_sha256", "review_sha256"):
        require(len({r[name] for r in bound.values()}) == 4, "network_shared_machine")
    return bound, policy_pin


def _scope(index, bound, pin, pair):
    return dict(schema="b3d.field.pair.1", release_id=index["release_id"], index_sha256=m20.digest(index),
                policy_sha256=pin, handshake=index["compatibility"]["network"],
                **{role: bound[role, platform] for role, platform in zip(ROLES, pair)})


def _latest(db, scope):
    row = db.execute("SELECT nonce,body,proof FROM network_pairs WHERE scope=? ORDER BY rowid DESC LIMIT 1",
                     (m20.digest(scope),)).fetchone()
    require(row is not None, "network_pair_missing")
    nonce, raw, proof = row
    challenge = field.unique(raw)
    require(HEX.fullmatch(nonce) and nonce == challenge["nonce"]
            and challenge["scope"] == scope, "network_registered_pair")
    return challenge, proof


def _issue(db, scope, hours):
    require(1 <= hours <= 720, "network_validity")
    issued = field.stamp()
    expires = (field.timestamp(issued) + timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    challenge = dict(scope=scope, nonce=secrets.token_hex(32), issued_at=issued, expires_at=expires)
    db.execute("CREATE TABLE IF NOT EXISTS network_pairs("
               "scope TEXT NOT NULL,nonce TEXT PRIMARY KEY,body BLOB NOT NULL,proof TEXT UNIQUE)")
    db.execute("INSERT INTO network_pairs VALUES (?,?,?,NULL)",
               (m20.digest(scope), challenge["nonce"], m20.encode(challenge)))
    return challenge


def _signed(folder, name, key):
    raw = field.read_plain(folder/(name+".json"), 8*1024**2)
    path = folder/(name+".sig")
    signature = field.read_plain(path, 64)
    field.check_signature(key, raw, path)
    require(signature == field.read_plain(path, 64), "network_signature_changed")
    doc = field.unique(raw)
    return doc, dict(document=m20.digest(raw), signature=m20.digest(signature))


def _pair(folder, challenge, policy, *, template=False):
    from scripts.m20_pair_capture import validate_pair
    roles = ROLES if template else (*ROLES, "review")
    require({p.relative_to(folder).as_posix() for p in field.files_under(folder)}
            == {r+ext for r in roles for ext in (".json", ".sig")}, "network_bundle")
    runs, pins = {}, {}
    scope = challenge["scope"]
    issued, expires = map(field.timestamp, (challenge["issued_at"], challenge["expires_at"]))
    starts, ends = [], []
    for role in ROLES:
        machine = policy["machines"][scope[role]["alias"]]
        runs[role], pins[role] = _signed(folder, role, machine["runner_public_key"])
        run = runs[role]
        require(run["schema"] == "b3d.field.pair-run.1" and run["role"] == role
                and run["request_digest"] == m20.digest(challenge)
                and run["binary_sha256"] == scope[role]["binary_sha256"]
                and run["identity_sha256"] == machine["identity_sha256"], "network_run_binding")
        starts.append(field.timestamp(run["started_at"]))
        ends.append(field.timestamp(run["finished_at"]))
    require(issued <= min(starts) <= max(starts) < min(ends) <= max(ends) <= expires, "network_live_window")
    session = validate_pair(challenge, runs)
    expected = dict(schema="b3d.field.pair-review.1", request_digest=m20.digest(challenge),
                    nonce=challenge["nonce"], runs=pins)
    if template:
        return dict(**expected, decision="pending", reviewed_at=None, confirmations=dict.fromkeys(CONFIRM, False))
    review, signed = _signed(folder, "review", policy["reviewer_public_key"])
    require(m20.encode(review) == m20.encode(dict(**expected, decision="approve",
            confirmations=dict.fromkeys(CONFIRM, True), reviewed_at=review["reviewed_at"])), "network_review")
    require(max(ends) <= field.timestamp(review["reviewed_at"]) <= min(expires, datetime.now(timezone.utc)),
            "network_review_time")
    return dict(server=scope["server"]["platform"], player=scope["player"]["platform"],
                session=session, proof=m20.digest(dict(review=signed, **expected)))


def _admit(db, store, challenge, policy, folder):
    nonce = challenge["nonce"]
    require(not folder.resolve().is_relative_to(store) and not store.is_relative_to(folder.resolve()),
            "network_store_overlap")
    parent = store/"network"
    parent.mkdir(mode=0o700, exist_ok=True)
    require(parent.resolve() == parent, "network_store")
    with TemporaryDirectory(dir=parent) as tmp:
        staging = Path(tmp)/"bundle"
        staging.mkdir()
        for p in field.files_under(folder):
            require(p.parent == folder and p.name in {r+ext for r in (*ROLES, "review") for ext in (".json", ".sig")},
                    "network_bundle")
            with (staging/p.name).open("xb") as stream:
                stream.write(field.read_plain(p, 8*1024**2))
        result = _pair(staging, challenge, policy)
        dest = parent/nonce
        require(not dest.exists() and not dest.is_symlink(), "network_destination")
        db.execute("UPDATE network_pairs SET proof=? WHERE nonce=?", (result["proof"], nonce))
        staging.rename(dest)
        return result


def verify(index_path, store, policy, receipts):
    """Read-only supplement to m20_independent.attach. Return no endpoint or host identifiers."""
    report = dict(schema="b3d.field.network.1", verified=False, routes=[], issues=[])
    try:
        raw = field.read_plain(index_path, 16*1024**2)
        index = field.read_index(index_path, m20.digest(raw))
        require(m20.encode(index) == raw, "network_index")
        with closing(field.ledger(store)) as db:
            db.execute("BEGIN")
            bound, pin = _originals(db, store, policy, index_path, index, receipts)
            sessions = set()
            for pair in MATRIX:
                try:
                    challenge, proof = _latest(db, _scope(index, bound, pin, pair))
                    require(proof is not None, "network_not_admitted")
                    row = _pair(store/"network"/challenge["nonce"], challenge, policy)
                    session = row.pop("session")
                    require(row["proof"] == proof and session not in sessions, "network_proof")
                    sessions.add(session)
                    report["routes"].append(row)
                except ERRORS:
                    report["issues"].append("network_invalid:" + "/".join(pair))
        report["verified"] = len(report["routes"]) == 4 and not report["issues"]
    except ERRORS:
        report["issues"].append("network_inputs_invalid")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("issue", "review-template", "admit"))
    for key in ("store", "index", "policy"):
        parser.add_argument("--"+key, type=Path, required=True)
    for key in ("index", "policy"):
        parser.add_argument("--"+key+"-sha256", required=True)
    for role in ROLES:
        parser.add_argument("--"+role, required=True, choices=PLATFORMS)
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--hours", type=int, default=48)
    args = parser.parse_args()
    try:
        store, index_path = args.store.absolute(), args.index.absolute()
        policy = field.load_policy(args.policy, args.policy_sha256)
        index = field.read_index(index_path, args.index_sha256)
        require(m20.digest(index) == args.index_sha256, "network_index")
        with closing(field.ledger(store)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            bound, pin = _originals(db, store, policy, index_path, index, policy_pin=args.policy_sha256)
            scope = _scope(index, bound, pin, (args.server, args.player))
            if args.action == "issue":
                result = _issue(db, scope, args.hours)
            else:
                challenge, proof = _latest(db, scope)
                require(args.bundle and proof is None and field.timestamp(challenge["expires_at"]) >=
                        datetime.now(timezone.utc), "network_pending")
                if args.action == "review-template":
                    result = _pair(args.bundle.absolute(), challenge, policy, template=True)
                else:
                    result = _admit(db, store, challenge, policy, args.bundle.absolute())
        print(json.dumps(result, indent=2))
        return 0
    except ERRORS as exc:
        print(json.dumps(dict(error=type(exc).__name__, detail=str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
