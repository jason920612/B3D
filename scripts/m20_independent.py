"""Issue one-use field challenges and import independently countersigned M20 observations.

This verifier never reads private keys. Its trust policy and ledger are caller-controlled
and must be separate from the returned evidence. No release or channel is created.
"""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError, m20, m20_evidence as evidence
from scripts import m20_readiness as ready
from scripts.m20_readiness import BACKENDS, CAPABILITIES, HEX, PLATFORMS, pin_file, require

ALIAS = re.compile(r"[a-z][a-z0-9-]{0,31}")
COMMON = ("physical_machine", "outside_build_host", "clean_account", "observed_live_run",
          "assigned_runner_key", "original_package_only", "before_after_same_machine")
ROLE_CHECKS = {
    "player": ("offline", "no_authoring_dependencies", "hardware_playback"),
    "server": ("no_gpu", "no_display_service", "no_audio_service"),
    "sdk": ("only_sdk_and_toolchain", "native_module_build"),
    "editor": ("no_blender", "editable_example", "hardware_playback"),
}
TOP = {"before.json", "after.json", "run.json", "run.sig", "review.json", "review.sig"}


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def timestamp(value):
    require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,7})?Z", value),
            "field_timestamp")
    return datetime.fromisoformat(value[:-1] + "+00:00")


def read_plain(path, limit=2**20):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_size <= limit and path.resolve() == path.absolute(),
            "field_input_path")
    return path.read_bytes()


def unique(raw):
    return evidence._parse(raw, "field_json")


def identity(data):
    # No machine serial numbers. This profile screens for drift and local copies, not identity by itself.
    return m20.digest({k: data[k] for k in ("platform", "os", "cpu", "memory", "gpu", "libraries")})


def enrollment(path, pin):
    _, data = pin_file(path, pin)
    require(data["schema"] == "b3d.machine.1" and data["platform"] in PLATFORMS, "field_machine_schema")
    return dict(platform=data["platform"], identity_sha256=identity(data))


def load_policy(path, pin):
    _, policy = pin_file(path, pin)
    require(policy["schema"] == "b3d.field-policy.1" and isinstance(policy["machines"], dict)
            and policy["machines"] and isinstance(policy["excluded_identities"], list)
            and policy["excluded_identities"] and all(HEX.fullmatch(x) for x in policy["excluded_identities"]),
            "field_policy")
    keys = [policy["reviewer_public_key"]]
    for name, machine in policy["machines"].items():
        require(ALIAS.fullmatch(name) and machine["platform"] in PLATFORMS
                and HEX.fullmatch(machine["identity_sha256"]) and
                machine["identity_sha256"] not in policy["excluded_identities"], "field_machine_policy")
        keys.append(machine["runner_public_key"])
    require(all(HEX.fullmatch(k) and k != "0"*64 for k in keys) and len(set(keys)) == len(keys),
            "field_distinct_keys")
    return policy


def check_signature(public_key, body, path):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    signature = read_plain(path, 64)
    require(len(signature) == 64, "field_signature_size")
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key)).verify(signature, body)
    except InvalidSignature:
        raise ValueError("field_signature") from None


def read_index(path, pin):
    _, index = pin_file(path, pin)
    require(index["external_distribution"] is False and index["release_id"] ==
            m20.digest({k: v for k, v in index.items() if k != "release_id"}), "field_index")
    cells = [(row["product"], row["platform"]) for row in index["packages"]]
    require(sorted(cells) == sorted(m20.MATRIX), "field_matrix")
    return index


def package(index, product, platform):
    row, = [r for r in index["packages"] if (r["product"], r["platform"]) == (product, platform)]
    ext = ".zip" if platform == "windows-x64" else ".tar.gz"
    require(row["filename"] == f"b3d-{product}-{platform}{ext}", "field_package_name")
    return row


def ledger(store, create=False):
    if create:
        store.mkdir(parents=True, exist_ok=True, mode=0o700)
    require(store.is_dir() and store.resolve() == store.absolute(), "field_store")
    db = store/"field.sqlite3"
    require((create and not db.exists() and not db.is_symlink()) or
            (db.is_file() and db.resolve() == db.absolute()), "field_registry")
    return sqlite3.connect(db, timeout=15)


def issue(store, policy, policy_pin, index, index_pin, alias, product, hours):
    machine = policy["machines"][alias]
    platform = machine["platform"]
    row = package(index, product, platform)
    require(1 <= hours <= 720, "field_validity")
    issued = stamp()
    expires = (timestamp(issued) + timedelta(hours=hours)).isoformat().replace("+00:00", "Z")
    request = dict(schema="b3d.field-challenge.1", challenge=secrets.token_hex(32), alias=alias,
                   policy_sha256=policy_pin, release_id=index["release_id"], index_sha256=index_pin,
                   mode=product, platform=platform, issued_at=issued, expires_at=expires,
                   artifact_id=row["artifact_id"], build_id=row["build_id"], manifest_digest=row["manifest_digest"],
                   confirmations=list(COMMON + ROLE_CHECKS[product]))
    with closing(ledger(store, True)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS requests (nonce TEXT PRIMARY KEY, body TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS receipts (nonce TEXT PRIMARY KEY, proof TEXT UNIQUE NOT NULL, "
                   "run_sha TEXT UNIQUE NOT NULL, review_sha TEXT UNIQUE NOT NULL)")
        db.execute("INSERT INTO requests VALUES (?,?)", (request["challenge"], json.dumps(request, sort_keys=True)))
    return request


def files_under(folder):
    require(folder.resolve() == folder.absolute() and folder.is_dir(), "field_directory")
    for path in folder.iterdir():
        info = path.lstat()
        require(not (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
                and not path.is_symlink(), "field_link")
        if stat.S_ISDIR(info.st_mode):
            yield from files_under(path)
        else:
            require(stat.S_ISREG(info.st_mode), "field_type")
            yield path


def verify_raw(folder, pin):
    sums = read_plain(folder/"SHA256SUMS", 4*1024**2)
    require(sha256(sums).hexdigest() == pin, "field_checksums")
    expected, folded = {}, set()
    for line in sums.decode("utf8").splitlines():
        digest, sep, name = line.partition("  ")
        require(HEX.fullmatch(digest) and sep and name and "\\" not in name and ":" not in name
                and all(part not in ("", ".", "..") for part in name.split("/"))
                and name.casefold() not in folded, "field_filename")
        folded.add(name.casefold())
        expected[name] = digest
    observed = {}
    for path in files_under(folder):
        name = path.relative_to(folder).as_posix()
        if name == "SHA256SUMS":
            continue
        require(name in expected, "field_unexpected_member")
        with path.open("rb") as stream:
            value = sha256()
            for block in iter(lambda: stream.read(1024**2), b""):
                value.update(block)
        observed[name] = value.hexdigest()
    require(observed and expected == observed, "field_inventory")
    return expected


def check_machine(folder, run, request, machine):
    copies = []
    for stage in ("before", "after"):
        path = folder/(stage + ".json")
        pin = run[stage + "_sha256"]
        _, record = pin_file(path, pin)
        checks = ready.inventory(request["platform"], (path, pin), request["release_id"], request["index_sha256"])
        require(checks["status"] == "measured" and record["environment"] != "wsl"
                and record["shared_host"] is not True, "field_not_independent")
        require(identity(record) == machine["identity_sha256"], "field_profile")
        require(record["cpu"]["instructions"] and any(record["libraries"].values()), "field_missing_baseline")
        copies.append(record)
    before, after = copies
    require(timestamp(request["issued_at"]) <= timestamp(run["started_at"]) <= timestamp(before["measured_at"])
            <= timestamp(after["measured_at"]) <= timestamp(run["finished_at"]) <= timestamp(request["expires_at"])
            and timestamp(run["started_at"]) < timestamp(run["finished_at"]), "field_run_interval")
    for key in ("tools", "environment", "shared_host"):
        require(before[key] == after[key], "field_host_drift")
    for key in ("filesystem", "total_bytes"):
        require(before["storage"][key] == after["storage"][key], "field_volume_drift")
    if request["mode"] == "server":
        require(not before["gpu"]["adapters"] and not before["gpu"].get("render_node_access"), "field_gpu_present")
    if request["mode"] == "sdk":
        compiler = "cl" if request["platform"] == "windows-x64" else "clang++"
        require(all(before["tools"].get(k) for k in (compiler, "cmake", "ninja")), "field_toolchain")
    return before


def observations(folder, request, machine, index_path, index):
    run = unique(read_plain(folder/"run.json"))
    require(run["schema"] == "b3d.field.1" and all(run[k] == request[k] for k in (
        "challenge", "alias", "mode", "platform", "release_id", "index_sha256")), "field_binding")
    product, platform = request["mode"], request["platform"]
    require(run["graphics"] is (product in ("editor", "player")), "field_graphics_mode")
    host = check_machine(folder, run, request, machine)
    root = folder/"host"/"evidence"
    hashes = verify_raw(root, run["host_checksums_sha256"])
    row = package(index, product, platform)
    require(all(row[k] == request[k] for k in ("artifact_id", "build_id", "manifest_digest")), "field_package")
    manifest = m20.archive.verify(index_path.parent / row["filename"], row)
    supplemental = {}
    if product == "editor":
        streams = verify_editor_sidecar(manifest, platform, index, index_path)
        supplemental["editor_stream_required"] = streams
        if (root/"editor-extra").exists():
            supplemental["editor_extra"] = editor_extra(root, index_path, request, host, hashes, streams)
    if product in ("player", "server"):
        from scripts.m20_field_native import inspect
        routes, proof = inspect(root, request, hashes, index)
    else:
        from scripts.m20_host_tools import verify
        checks = verify(root, index_path, request["challenge"], product, platform)
        require(checks["passed"] is True and all(checks[k] == request[k] for k in (
            "artifact_id", "build_id", "manifest_digest")), "field_authoring")
        routes, proof = checks["routes"], hashes[checks["freshness"]]
    require(set(routes) == (set(BACKENDS[platform]) if run["graphics"] else set()), "field_routes")
    for name, route in routes.items():
        require(route["hardware"] is True and host["gpu"][name+"_loader"] is True
                and not re.search(r"llvmpipe|lavapipe|swiftshader|warp|basic render|software|unknown", route["device"], re.I)
                and any(route["device"] == adapter["name"] and adapter["driver_version"]
                        for adapter in host["gpu"]["adapters"]), "field_adapter")
    return proof, routes, supplemental


def editor_extra(root, index_path, request, host, hashes, streams):
    """Recheck the optional raw extension under the same countersigned run."""
    from scripts.m20_field_editor_extra import verify
    members = {k: v for k, v in hashes.items() if k.startswith("editor-extra/")}
    require(members, "field_editor_extra_empty")
    extra = verify(root, index_path, request, host)
    require(extra["evidence_sha256"] == m20.digest(members)
            and type(extra["interactive_editor_viewport"]) is bool
            and type(extra["independent_editor_stream"]) is bool
            and (streams or not extra["independent_editor_stream"]), "field_editor_extra")
    return {k: extra[k] for k in ("interactive_editor_viewport", "independent_editor_stream", "evidence_sha256")}


def verify_editor_sidecar(manifest, platform, index, index_path):
    """Compare the controller's original products. This does not attest a live field stream."""
    prefix = ".runtime/game/build/"
    names = {"b3d-server", "b3d-server.exe"}
    embedded = {f["path"].removeprefix(prefix): f["sha256"] for f in manifest["files"]
                if f["path"].startswith(prefix) and f["path"].removeprefix(prefix) in names}
    if not embedded:
        return False
    dedicated = package(index, "server", platform)
    authority = m20.archive.verify(index_path.parent / dedicated["filename"], dedicated)
    server = "b3d-server.exe" if platform == "windows-x64" else "b3d-server"
    digest, = [f["sha256"] for f in authority["files"] if f["path"] == server]
    # Only dedicated servers and players declare a top-level network handshake in M20.
    require(embedded == {server: digest} and authority["network"] == index["compatibility"]["network"],
            "field_editor_server")
    return True


def confirm(folder, request, policy, policy_pin):
    machine = policy["machines"][request["alias"]]
    require(request["policy_sha256"] == policy_pin and machine["platform"] == request["platform"],
            "field_policy_changed")
    raw = read_plain(folder/"run.json")
    check_signature(machine["runner_public_key"], raw, folder/"run.sig")
    signed = read_plain(folder/"review.json")
    check_signature(policy["reviewer_public_key"], signed, folder/"review.sig")
    review = unique(signed)
    run = unique(raw)
    require(review["schema"] == "b3d.field-review.1" and review["decision"] == "approve"
            and review["run_sha256"] == sha256(raw).hexdigest() and review["request_digest"] == m20.digest(request)
            and review["challenge"] == request["challenge"], "field_review_binding")
    expected = set(COMMON + ROLE_CHECKS[request["mode"]])
    require(set(review["confirmations"]) == expected and
            all(review["confirmations"][k] is True for k in expected), "field_review_scope")
    require(timestamp(run["finished_at"]) <= timestamp(review["reviewed_at"]) <= timestamp(request["expires_at"])
            and timestamp(review["reviewed_at"]) <= datetime.now(timezone.utc), "field_review_time")
    return sha256(raw).hexdigest(), sha256(signed).hexdigest()


def check_folder(folder):
    for path in files_under(folder):
        name = path.relative_to(folder).as_posix()
        require(name in TOP or name.startswith("host/evidence/"), "field_unexpected_file")


def inspect_bundle(folder, request, policy, policy_pin, index_path, index):
    check_folder(folder)
    require(index["release_id"] == request["release_id"] and m20.digest(index) == request["index_sha256"],
            "field_release_changed")
    run_sha, review_sha = confirm(folder, request, policy, policy_pin)
    machine = policy["machines"][request["alias"]]
    proof, routes, supplemental = observations(folder, request, machine, index_path, index)
    # Check both signatures again after observing the complete snapshot.
    require((run_sha, review_sha) == confirm(folder, request, policy, policy_pin), "field_snapshot_changed")
    return dict(proof=proof, run_sha256=run_sha, review_sha256=review_sha, challenge=request["challenge"],
                platform=request["platform"], product=request["mode"], artifact_id=request["artifact_id"],
                routes=routes, **supplemental)


def stored_request(db, challenge):
    require(HEX.fullmatch(challenge), "field_challenge")
    row = db.execute("SELECT body FROM requests WHERE nonce=?", (challenge,)).fetchone()
    require(row is not None, "field_not_issued")
    request = unique(row[0])
    require(request["challenge"] == challenge, "field_registry_mismatch")
    return request


def review_template(store, policy, policy_pin, index_path, index, folder):
    """Check the enrolled runner's response before soliciting independent human approval."""
    check_folder(folder)
    raw = read_plain(folder/"run.json")
    challenge = unique(raw)["challenge"]
    with closing(ledger(store)) as db:
        request = stored_request(db, challenge)
        require(not db.execute("SELECT 1 FROM receipts WHERE nonce=?", (challenge,)).fetchone(),
                "field_challenge_consumed")
    require(request["policy_sha256"] == policy_pin and index["release_id"] == request["release_id"]
            and m20.digest(index) == request["index_sha256"], "field_request_changed")
    require(timestamp(request["expires_at"]) >= datetime.now(timezone.utc), "field_expired")
    machine = policy["machines"][request["alias"]]
    check_signature(machine["runner_public_key"], raw, folder/"run.sig")
    observations(folder, request, machine, index_path, index)
    return dict(schema="b3d.field-review.1", challenge=challenge, run_sha256=sha256(raw).hexdigest(),
                request_digest=m20.digest(request), decision="pending", reviewed_at=None,
                confirmations={k: False for k in request["confirmations"]})


def admit(store, policy, policy_pin, index_path, index, folder):
    require(store.resolve() != folder.resolve() and not store.resolve().is_relative_to(folder.resolve()),
            "field_store_inside_bundle")
    challenge = unique(read_plain(folder/"run.json"))["challenge"]
    with closing(ledger(store)) as db:
        request = stored_request(db, challenge)
        require(not db.execute("SELECT 1 FROM receipts WHERE nonce=?", (challenge,)).fetchone(),
                "field_challenge_consumed")
        require(timestamp(request["expires_at"]) >= datetime.now(timezone.utc), "field_expired")
        check_folder(folder)
        with TemporaryDirectory(dir=store) as temporary:
            snapshot = Path(temporary).resolve() / "response"
            shutil.copytree(folder, snapshot, symlinks=True)
            result = inspect_bundle(snapshot, request, policy, policy_pin, index_path, index)
            final = store/challenge
            with db:
                db.execute("BEGIN IMMEDIATE")
                require(not db.execute("SELECT 1 FROM receipts WHERE nonce=? OR proof=? OR run_sha=? OR review_sha=?",
                                       (challenge, result["proof"], result["run_sha256"], result["review_sha256"])
                                       ).fetchone(), "field_replay")
                require(not final.exists() and not final.is_symlink(), "field_destination_exists")
                db.execute("INSERT INTO receipts VALUES (?, ?, ?, ?)",
                           (challenge, result["proof"], result["run_sha256"], result["review_sha256"]))
                snapshot.rename(final)
    return result


NETWORK = "independent_network_unverified"
VIEWPORT = "interactive_editor_viewport_unverified"
EDITOR_STREAM = "independent_editor_stream_unverified"
SUPPLEMENTAL = (NETWORK, VIEWPORT, EDITOR_STREAM)
TRANSACTION_CHECKS = {"distribution_approval_unverified", "signing_unverified"}
LOCAL_LIMITATIONS = {
    "shared_host", "wsl", "host_type_unknown", "inventory_not_attested_by_run",
    "clean_host_unverified", "inventory_incomplete", "gpu_free_host_unverified",
    "sdk_tool_inventory_incomplete", "trace_os_differs_from_inventory",
} | {backend + suffix for backend in ("d3d12", "vulkan")
     for suffix in ("_hardware_unverified", "_adapter_not_in_inventory", "_loader_unverified")}


def network_binding(receipts):
    fields = ("platform", "product", "artifact_id", "challenge", "proof", "run_sha256", "review_sha256")
    records = sorted(receipts, key=lambda r: (r["platform"], r["product"]))
    return m20.digest([{key: row[key] for key in fields} for row in records])


def network_evidence(data, receipts):
    """Require the complete directed matrix and bind it to the four current admissions."""
    require(data["schema"] == "b3d.field.network.1" and data["verified"] is True
            and data["issues"] == [] and isinstance(data["routes"], list), "field_network")
    expected = {(a, b) for a in PLATFORMS for b in PLATFORMS}
    routes = sorted(({k: r[k] for k in ("server", "player", "proof")} for r in data["routes"]),
                    key=lambda r: (r["server"], r["player"]))
    require(len(routes) == 4 and {(r["server"], r["player"]) for r in routes} == expected
            and all(HEX.fullmatch(r["proof"]) for r in routes)
            and len({r["proof"] for r in routes}) == 4, "field_network_routes")
    return dict(schema=data["schema"], verified=True, routes=routes, issues=[],
                receipts_sha256=network_binding(receipts))


def network_receipts(report):
    return [item["independent_receipt"] for item in report["items"]
            if item["product"] in ("player", "server") and item["independent_machine"] == "verified"]


def required_gaps(report):
    """Check positive coverage as well as blockers, so deleting a blocker never grants eligibility."""
    gaps = set()
    receipts = network_receipts(report)
    network = report.get("independent_network")
    if not network or len(receipts) != 4 or network_evidence(network, receipts) != network:
        gaps.add(NETWORK)
    streams = report["checks"].get("required_editor_streams", 0)
    require(streams in (0, 2), "field_editor_scope")
    editors = {row["platform"]: row for row in report["items"] if row["product"] == "editor"}
    proofs = set()
    for platform in PLATFORMS:
        item = editors[platform]
        receipt = item.get("independent_receipt", {}) if item["independent_machine"] == "verified" else {}
        extra = receipt.get("editor_extra", {})
        if receipt:
            require(receipt["editor_stream_required"] is bool(streams), "field_editor_scope")
        if extra:
            pin = extra["evidence_sha256"]
            require(HEX.fullmatch(pin) and pin not in proofs, "field_editor_extra_reuse")
            proofs.add(pin)
        if extra.get("interactive_editor_viewport") is not True:
            gaps.add(VIEWPORT)
        if streams and extra.get("independent_editor_stream") is not True:
            gaps.add(EDITOR_STREAM)
    return gaps


def attach_supplemental(report, index_path, store, policy):
    report.pop("independent_network", None)
    report["independent_network_issues"] = ["network_machine_missing"]
    receipts = network_receipts(report)
    if len(receipts) == 4:
        from scripts.m20_field_network import verify
        data = verify(index_path, store, policy, receipts)
        if data["verified"] is True:
            report["independent_network"] = network_evidence(data, receipts)
            report["independent_network_issues"] = []
        else:
            messages = [s for s in data.get("issues", []) if isinstance(s, str)
                        and re.fullmatch(r"network_inputs_invalid|network_invalid:(?:windows|linux)-x64/(?:windows|linux)-x64", s)]
            report["independent_network_issues"] = sorted(messages) or ["network_unverified"]
    gaps = required_gaps(report)
    checks = report["checks"]
    checks["independent_network_routes"] = 0 if NETWORK in gaps else 4
    checks["independent_viewports_observed"] = 0
    checks["independent_editor_streams_observed"] = 0
    report["blockers"] = [b for b in report["blockers"] if b not in SUPPLEMENTAL] + sorted(gaps)
    for item in report["items"]:
        remaining = set()
        if item["product"] in ("player", "server") and NETWORK in gaps:
            remaining.add(NETWORK)
        if item["product"] == "editor":
            extra = (item["independent_receipt"].get("editor_extra", {})
                     if item["independent_machine"] == "verified" else {})
            if extra.get("interactive_editor_viewport") is not True:
                remaining.add(VIEWPORT)
            else:
                checks["independent_viewports_observed"] += 1
            if checks.get("required_editor_streams"):
                if extra.get("independent_editor_stream") is not True:
                    remaining.add(EDITOR_STREAM)
                else:
                    checks["independent_editor_streams_observed"] += 1
        item["blockers"] = [b for b in item["blockers"] if b not in SUPPLEMENTAL] + sorted(remaining)
    checks["independent_requirements_complete"] = (report["clean_host_verified"] and not gaps
                                                   and not (set(report["blockers"]) - TRANSACTION_CHECKS)
                                                   and not any(row["blockers"] for row in report["items"]))


def attach(report, source, machines, independent):
    """Reverify admitted files every time. A newer invalid result cannot restore an older one."""
    store, policy_path, policy_pin = independent
    store, policy_path, policy_pin = Path(store), Path(policy_path), policy_pin.lower()
    policy = load_policy(policy_path, policy_pin)
    excluded = set(policy["excluded_identities"])
    for platform in PLATFORMS:
        if platform in machines and report["inventories"][platform]["status"] == "measured":
            excluded.add(enrollment(*machines[platform])["identity_sha256"])
    idx_path = source/"packages/index.json"
    index = read_index(idx_path, report["index_sha256"])
    latest = {}
    with closing(ledger(store)) as db:
        for nonce, proof, raw, signed in db.execute("SELECT * FROM receipts ORDER BY rowid"):
            request = stored_request(db, nonce)
            if request["release_id"] == report["release_id"]:
                latest[request["mode"], request["platform"]] = request, (proof, raw, signed)
        for item in report["items"]:
            key = (item["product"], item["platform"])
            item["independent_issues"] = []
            if key not in latest:
                item["independent_issues"].append("field_run_missing")
                continue
            request, registered = latest[key]
            try:
                require(item["local_evidence"] == "local", "field_local_evidence_incomplete")
                require(report["checks"]["inventory_valid"], "field_missing_producer_inventory")
                require(policy["machines"][request["alias"]]["identity_sha256"] not in excluded, "field_shared_profile")
                result = inspect_bundle(store/request["challenge"], request, policy, policy_pin, idx_path, index)
                require((result["proof"], result["run_sha256"], result["review_sha256"]) == registered
                        and result["artifact_id"] == item["artifact_id"], "field_receipt_changed")
                platform = "win" if item["platform"] == "windows-x64" else "linux"
                if item["product"] == "player":
                    ref = unique(read_plain(source/f"host-{platform}"/"reference.json"))
                    field_ref = unique(read_plain(store/request["challenge"]/"host/evidence/reference.json"))
                    require(field_ref["digest"] == ref["digest"], "field_mission_mismatch")
                    require(result["proof"] != sha256(ref["instance_id"].encode()).hexdigest(),
                            "field_local_reuse")
                if item["product"] == "server":
                    for prefix in ("host-", "host-server-"):
                        row = unique(read_plain(source/(prefix+platform)/"inspect.json"))
                        require(result["proof"] != sha256(row["result"]["authority_epoch"].encode()).hexdigest(),
                                "field_local_reuse")
            except (B3DError, KeyError, AttributeError, TypeError, IndexError, ValueError, OSError, evidence.Issue) as exc:
                item["independent_issues"].append(str(exc) if re.fullmatch(r"field_[a-z_]+", str(exc))
                                                  else "field_invalid_or_missing")
                report["blockers"].append("field_invalid:{platform}/{product}".format(**item))
                continue
            item["independent_machine"] = "verified"
            item["independent_receipt"] = result
            item["local_blockers"] = item["blockers"]
            item["blockers"] = [b for b in item["blockers"] if b not in LOCAL_LIMITATIONS]
    checks = report["checks"]
    count = sum(item["independent_machine"] == "verified" for item in report["items"])
    checks["independent_cells"] = count
    checks["independent_invalid"] = sum("field_run_missing" not in c["independent_issues"]
                                        and bool(c["independent_issues"]) for c in report["items"])
    report["clean_host_verified"] = count == checks["required_cells"]
    report["field_policy_sha256"] = policy_pin
    if not count:
        attach_supplemental(report, idx_path, store, policy)
        return
    report["scope"] = "local_with_reviewed_field_evidence"
    report["local_hardware_graphics_gaps"] = report["hardware_graphics_gaps"]
    covered = {(c["platform"], c["product"], b) for c in report["items"]
               for b in c.get("independent_receipt", {}).get("routes", {})}
    gaps = [r for r in report["hardware_graphics_gaps"]
            if (r["platform"], r["product"], r["backend"]) not in covered]
    report["hardware_graphics_gaps"] = gaps
    checks["local_hardware_graphics_observed"] = checks["hardware_graphics_observed"]
    checks["hardware_graphics_observed"] = checks["required_graphics"] - len(gaps)
    report["blockers"] = [b for b in report["blockers"] if not b.startswith("hardware_graphics_unverified:")]
    report["blockers"].extend("hardware_graphics_unverified:{platform}/{product}/{backend}".format(**r) for r in gaps)
    if report["clean_host_verified"]:
        report["blockers"].remove("independent_machine_evidence_missing")
    attach_supplemental(report, idx_path, store, policy)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    enroll = sub.add_parser("identity", help="Compute a non-unique environment profile, without machine IDs")
    enroll.add_argument("inventory", type=Path)
    enroll.add_argument("pin")
    for action in ("issue", "review-template", "import"):
        cmd = sub.add_parser(action)
        cmd.add_argument("--store", type=Path, required=True, help="Private controller ledger directory")
        cmd.add_argument("--policy", type=Path, required=True)
        cmd.add_argument("--policy-sha256", required=True)
        cmd.add_argument("--index", type=Path, required=True)
        cmd.add_argument("--index-sha256", required=True)
        if action == "issue":
            cmd.add_argument("--alias", required=True)
            cmd.add_argument("--product", required=True, choices=sorted(CAPABILITIES))
            cmd.add_argument("--valid-hours", type=int, default=48)
        else:
            cmd.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.action == "identity":
            result = enrollment(args.inventory, args.pin)
        else:
            if args.action != "issue":
                bundle = args.bundle.resolve()
                require(not any(path.resolve().is_relative_to(bundle)
                                for path in (args.store, args.policy, args.index))
                        and not bundle.is_relative_to(args.store.resolve()), "field_control_inside_bundle")
            policy_pin = args.policy_sha256.lower()
            index_pin = args.index_sha256.lower()
            policy = load_policy(args.policy, policy_pin)
            index = read_index(args.index, index_pin)
            if args.action == "issue":
                req = issue(args.store, policy, policy_pin, index, index_pin, args.alias, args.product, args.valid_hours)
                result = dict(request=req, request_digest=m20.digest(req))
            elif args.action == "review-template":
                result = review_template(args.store, policy, policy_pin, args.index, index, args.bundle)
            else:
                result = admit(args.store, policy, policy_pin, args.index, index, args.bundle)
        print(json.dumps(result, indent=2))
        return 0
    except (B3DError, KeyError, OSError, ValueError, TypeError, AttributeError, IndexError, ImportError,
            evidence.Issue, sqlite3.Error) as exc:
        print(json.dumps(dict(error=type(exc).__name__, detail=str(exc))), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
