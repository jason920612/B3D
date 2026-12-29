"""M20 更新端到端驗收。只用本機測試簽章、回環 HTTP 或 HTTPS 和全新安裝根。"""
import argparse
from contextlib import contextmanager
from hashlib import file_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
from threading import Thread
import time

from m20_tuf_fixture import BASE, create_fixture


PLATFORM = "windows-x64" if os.name == "nt" else "linux-x64"
SUFFIX = ".exe" if os.name == "nt" else ""
PROJECT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def check(condition, message):
    if not condition:
        raise AssertionError(message)


def test_tls(folder, report):
    from datetime import datetime, timedelta, timezone
    from ipaddress import ip_address
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    now = datetime.now(timezone.utc)
    issuer = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "B3D temporary loopback CA")])
    ca_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key = ec.generate_private_key(ec.SECP256R1())

    def certificate(name, key, ca):
        builder = (x509.CertificateBuilder().subject_name(name).issuer_name(issuer)
                   .serial_number(x509.random_serial_number()).public_key(key.public_key())
                   .not_valid_before(now-timedelta(minutes=1)).not_valid_after(now+timedelta(hours=1))
                   .add_extension(x509.BasicConstraints(ca, 0 if ca else None), critical=True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
                   .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
                   .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                                                key_encipherment=False, data_encipherment=False, key_agreement=False,
                                                key_cert_sign=ca, crl_sign=ca, encipher_only=False, decipher_only=False),
                                  critical=True))
        if not ca:
            builder = (builder.add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address("127.0.0.1"))]),
                                             critical=False)
                       .add_extension(x509.ExtendedKeyUsage([x509.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False))
        return builder.sign(ca_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)

    ca, cert, key = folder/"ca.pem", folder/"loopback.pem", folder/"key.pem"
    ca.write_bytes(certificate(issuer, ca_key, True))
    cert.write_bytes(certificate(x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "127.0.0.1")]),
                                 leaf_key, False))
    key.write_bytes(leaf_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    key.unlink()
    report["tls"] = dict(ca_sha256=digest(ca), certificate_sha256=digest(cert), alerts=[])
    return context, ca


class TestServer(ThreadingHTTPServer):
    def get_request(self):
        try:
            return super().get_request()
        except ssl.SSLError as exc:
            self.alerts.append(exc.reason)
            raise


class Handler(BaseHTTPRequestHandler):
    """只提供目前測試倉的單一檔案，支援更新器的單段 Range。"""
    def log_message(self, *args):
        pass

    def do_GET(self):
        repo = self.server.active
        span = self.headers.get("Range")
        request = dict(repo=repo, path=self.path, range=span, status=404)
        if isinstance(self.connection, ssl.SSLSocket):
            request["tls"] = self.connection.version()
        self.server.requests.append(request)
        match = re.fullmatch(r"/(metadata|targets)/([a-zA-Z0-9_-][a-zA-Z0-9._-]*)", self.path)
        if not match:
            return self.send_error(404)
        source = Path(self.server.repositories[repo]).joinpath(*match.groups())
        if not source.is_file():
            return self.send_error(404)
        size = source.stat().st_size
        first, last = 0, size - 1
        if span:
            bounds = re.fullmatch(r"bytes=(\d+)-(\d+)", span)
            if not bounds or not 0 <= int(bounds[1]) <= int(bounds[2]) < size:
                request["status"] = 416
                return self.send_error(416)
            first, last = map(int, bounds.groups())
        request.update(status=206 if span else 200, size=last-first+1)
        self.send_response(request["status"])
        self.send_header("Content-Length", str(request["size"]))
        if span:
            self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
        self.end_headers()
        with source.open("rb") as stream:
            stream.seek(first)
            self.wfile.write(stream.read(request["size"]))


@contextmanager
def repository(fixture, report, https):
    with tempfile.TemporaryDirectory(prefix="b3d-loopback-") as tmp, TestServer(("127.0.0.1", 0), Handler) as server:
        server.ca = None
        if https:
            context, server.ca = test_tls(Path(tmp), report)
            server.alerts = report["tls"]["alerts"]
            server.socket = context.wrap_socket(server.socket, server_side=True)
        server.repositories = fixture["repositories"]
        server.active = "graphics"
        server.requests = report["http"]
        report["repository"] = f"{'https' if https else 'http'}://127.0.0.1:{server.server_port}/"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join()
    report["repository_stopped"] = True


def run(report, label, args, *, stdin=None, cwd=PROJECT, ca=None):
    command = list(map(str, args))
    record = dict(case=label, command=command, cwd=str(cwd), request=stdin)
    report["commands"].append(record)
    data = json.dumps(stdin, ensure_ascii=False).encode() if stdin is not None else b""
    start = time.monotonic()
    env = None
    if ca:
        env = dict(os.environ, SSL_CERT_FILE=str(ca))
        record["ca_sha256"] = digest(ca)
    proc = subprocess.run(command, input=data, capture_output=True, cwd=cwd, timeout=660, env=env)
    record.update(returncode=proc.returncode, elapsed_ms=round((time.monotonic()-start)*1000),
                  stderr=proc.stderr.decode("utf8", "replace"))
    try:
        record["response"] = json.loads(proc.stdout)
    except ValueError:
        record["stdout"] = proc.stdout.decode("utf8", "replace")
        raise
    return proc.returncode, record["response"]


def exercise(home, fixture, updater, installer, report, https):
    root = Path(fixture["root"])
    roots = [home / "海岸 甲", home / "海岸 乙"]
    cache = home / "cache"
    releases = {}
    for name in ("graphics", "harbor", "beacon"):
        index = BASE / name / "packages/index.json"
        info = json.loads(index.read_bytes())
        row, = [x for x in info["packages"] if x["platform"] == PLATFORM and x["product"] == "player"]
        releases[name] = dict(release_id=info["release_id"], index_sha256=digest(index),
                              manifest_digest=row["manifest_digest"], artifact_id=row["artifact_id"])
    report["releases"] = releases
    # 安裝器的信任依據來自已在本機驗過的 Beacon，並非剛收到的下載內容。
    beacon = BASE / "beacon" / "離線 測試" / PLATFORM / "player"
    manifest = beacon / "manifest.json"
    check(digest(manifest) == releases["beacon"]["manifest_digest"], "Beacon manifest mismatch")
    name = "b3d-install" + SUFFIX
    pin, = [f["sha256"] for f in json.loads(manifest.read_bytes())["files"] if f["path"] == name]
    tool = (installer or beacon / name).resolve(strict=True)
    check(digest(tool) == pin, "Expected the pinned Beacon installer")
    command = [updater.resolve(strict=True)] if updater else [sys.executable, "-m", "b3d.m20_update"]
    report.update(root_sha256=digest(root), installer_sha256=pin, targets=list(map(str, roots)),
                  updater_sha256=digest(command[0]) if updater else digest(PROJECT/"b3d/m20_update.py"))
    code, cap = run(report, "installer", [tool, "capabilities"])
    check(code == 0 and cap["platform"] == PLATFORM and cap["test_build"] is False, "Installer capabilities")
    expected = {}

    def inspect(label, current):
        request = dict(protocol="1.0", request_id=label, operation="game.install.inspect",
                       targets=report["targets"], parameters={})
        code, data = run(report, label+"-inspect", [tool, "--json"], stdin=request)
        check(code == 0 and data["success"], label+" inspect")
        items = data["result"]["items"]
        check(len(items) == len(roots), label+" target count")
        for target, item in zip(roots, items):
            check(Path(item["target"]) == target and item["current"] == current, label+" current")
            check(set(item["versions"]) == set(expected) and not item["retained"], label+" versions")
            for rid, version_info in item["versions"].items():
                check(version_info["verified"] and version_info["manifest_digest"] == expected[rid]["manifest_digest"]
                      and version_info["trusted_index_sha256"] == expected[rid]["index_sha256"], label+" inventory")
                check(Path(version_info["path"]).resolve().is_relative_to(target), label+" version path")
        return items

    def states():
        return [digest(path/".b3d-install/state.json") for path in roots]

    current = None
    with repository(fixture, report, https) as server:
        def update(label, repo, release, previous, key, reject=False):
            server.active = repo
            rid = releases[release]["release_id"]
            start = len(server.requests)
            args = [*command, "update", "--repository", report["repository"], "--root", root,
                    "--root-sha256", report["root_sha256"], "--cache", cache, "--product", "player",
                    "--installer", tool, "--installer-sha256", pin, "--expected-release-id", previous or "none",
                    "--release-id", rid, "--idempotency-key", key]
            for path in roots:
                args.extend(["--target", path])
            if https and label == "graphics":
                # Same binary, URL, request, and cache. Only the next subprocess trusts the temporary CA.
                code, data = run(report, "untrusted-https", args)
                check(code != 0 and data["success"] is False and data["error"]["code"] in
                      ("EXECUTION_FAILED", "PERMISSION_DENIED"), "Untrusted TLS unexpectedly accepted")
                check(server.alerts and not server.requests and not any(t.exists() for t in roots),
                      "Untrusted TLS did not stop before HTTP")
            code, data = run(report, label, args, ca=server.ca)
            requests = server.requests[start:]
            check(any(r["path"] == "/metadata/timestamp.json" and r["status"] == 200 for r in requests),
                  label+" missing timestamp fetch")
            if reject:
                check(code != 0 and data["success"] is False and data["error"]["code"] == "PERMISSION_DENIED",
                      label+" did not reject untrusted metadata")
                check(not any(r["path"].startswith("/targets/") for r in requests), label+" target fetched")
                return
            check(code == 0 and data["success"], label+" update failed")
            result = data["result"]
            check(result["index_sha256"] == releases[release]["index_sha256"] and
                  result["transfer"]["artifact_id"] == releases[release]["artifact_id"], label+" transfer")
            items = result["items"]
            check(len(items) == len(roots), label+" incomplete update")
            for path, item in zip(roots, items):
                check(Path(item["target"]) == path and item["ok"] and item["current"] == rid, label+" target")
            return result

        for name in ("graphics", "harbor", "beacon"):
            result = update(name, name, name, current, name)
            current = releases[name]["release_id"]
            expected[current] = releases[name]
            inspect(name, current)
            before = states()
            report["state_sha256"][name] = before
            if name == "graphics":
                replay = update("replay", name, name, None, name)
                check(all(item["replayed"] for item in replay["items"]), "Missing replay")
                # One already installed target and one fresh target must commit independently.
                extra = home / "海岸 丙"
                retry_state = None
                for attempt in range(2):
                    code, partial = run(report, f"partial-{attempt}", [
                        *command, "update", "--repository", report["repository"], "--root", root,
                        "--root-sha256", report["root_sha256"], "--cache", cache, "--product", "player",
                        "--installer", tool, "--installer-sha256", pin, "--expected-release-id", "none",
                        "--release-id", current, "--idempotency-key", "mixed-roots",
                        "--target", roots[0], "--target", extra], ca=server.ca)
                    check(code==8 and not partial["success"] and partial["error"]["code"]=="PARTIAL",
                          "Partial failure not reported")
                    conflict, installed = partial["error"]["details"]["items"]
                    check(not conflict["ok"] and conflict["error"]["code"]=="REVISION_CONFLICT"
                          and Path(conflict["target"])==roots[0] and states()==before, "Stale root changed")
                    check(installed["ok"] and installed["current"]==current and Path(installed["target"])==extra
                          and installed["versions"][current]["verified"], "Independent root not installed")
                    now = digest(extra/".b3d-install/state.json")
                    if attempt:
                        check(installed["replayed"] and now==retry_state, "Repeated partial mutated state")
                    retry_state = now
                check([i["receipt"] for i in replay["items"]] == [i["receipt"] for i in result["items"]],
                      "Replay changed the original receipts")
                check(states() == before and replay["transfer"]["downloaded_bytes"] == 0, "Replay rewrote data")
        for name in ("unsigned", "invalid", "expired", "downgrade"):
            repo = "harbor" if name == "downgrade" else name
            update(name, repo, "harbor" if name == "downgrade" else "beacon", current, name, reject=True)
            inspect(name, current)
            report["state_sha256"][name] = states()
            check(states() == before, name+" changed installation state")

    if https:
        check(all(row.get("tls") for row in report["http"]), "Expected HTTPS throughout")
    # 服務已關閉。只啟動 inspect 核實的安裝版本，不從下載或解壓目錄啟動。
    for n, item in enumerate(inspect("offline", current)):
        exe = Path(item["versions"][current]["path"]) / ("b3d-player"+SUFFIX)
        code, game = run(report, f"offline-{n}", [exe, "--headless"], cwd=home)
        check(code == 0 and game["policy"]["status"] == "completed" and
              game["observation"]["stage"] == "completed" and game["observation"]["returned"], "Offline quest")
        report["offline"].append(dict(target=item["target"], current=current, sha256=digest(exe),
                                      tick=game["tick"], digest=game["digest"]))
    check(states() == before, "Offline launch changed installation state")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updater", type=Path, help="獨立更新程式，預設使用本 Python 的 b3d.m20_update")
    parser.add_argument("--https", action="store_true", help="先拒絕未受信任的回環憑證，再只對更新器子程序信任臨時 CA")
    parser.add_argument("--installer", type=Path, help="與本機 Beacon 清單相符的正式安裝器")
    parser.add_argument("--report", type=Path, required=True, help="尚未建立的報告檔")
    args = parser.parse_args()
    args.report.parent.mkdir(parents=True, exist_ok=True)
    report = dict(passed=False, platform=PLATFORM, host=platform.platform(), python=sys.version,
                  dependencies={key: version(key) for key in ("tuf", "securesystemslib", "cryptography")},
                  commands=[], http=[], offline=[], state_sha256={})
    with args.report.open("x", encoding="utf8") as output:
        try:
            fixture = create_fixture()
            home = Path(fixture["path"]).resolve()
            check(home.parent == Path(tempfile.gettempdir()).resolve() and home.name.startswith("b3d-m20-tuf-"),
                  "Expected a private fixture directory")
            try:
                exercise(home, fixture, args.updater, args.installer, report, args.https)
            finally:
                shutil.rmtree(home)
            report["passed"] = True
        except Exception as error:
            report["failure"] = repr(error)
            raise
        finally:
            json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps({"passed": True, "platform": PLATFORM, "report": str(args.report),
                      "commands": len(report["commands"]), "offline": len(report["offline"])}))


if __name__ == "__main__":
    main()
