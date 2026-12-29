"""Ephemeral TUF repositories. No signing keys persisted and no publishing path."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import HTTPServer
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_m20_update import Handler
from m20_tuf_fixture import (CryptoSigner, Metadata, MetaFile, Root, Snapshot, TargetFile,
                             Targets, Timestamp, _copy_targets)
from b3d import m20_delta


def sign(repo, targets, version, keys, expiry, invalid=False):
    md = repo / "metadata"
    md.mkdir()
    entries = Metadata(Targets(version=version, expires=expiry, targets=targets))
    entries.sign(keys["targets"])
    payload = entries.to_bytes()
    (md / f"{version}.targets.json").write_bytes(payload)
    snapshot = Metadata(Snapshot(version=version, expires=expiry, meta={
        "targets.json": MetaFile.from_data(version, payload, ["sha256"])}))
    snapshot.sign(keys["snapshot"])
    payload = snapshot.to_bytes()
    (md / f"{version}.snapshot.json").write_bytes(payload)
    timestamp = Metadata(Timestamp(version=version, expires=expiry,
                                   snapshot_meta=MetaFile.from_data(version, payload, ["sha256"])))
    timestamp.sign(keys["timestamp"])
    if invalid:
        timestamp.signed.expires += timedelta(minutes=1)
    (md / "timestamp.json").write_bytes(timestamp.to_bytes())


class Routed(Handler):
    def do_GET(self):
        route, sep, suffix = self.path[1:].partition("/")
        if not sep or route not in self.server.repositories:
            return self.send_error(404)
        self.server.active = route
        self.path = "/" + suffix
        super().do_GET()


def rows(path):
    return {p["filename"]: p for p in json.loads((path / "index.json").read_bytes())["packages"]}


@contextmanager
def repository(home: Path, before: Path, after: Path, *, mutate=None, platform=None, product=None):
    expiry = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(hours=2)
    root = Metadata(Root(expires=expiry, consistent_snapshot=True))
    keys = {role: CryptoSigner.generate_ed25519() for role in root.signed.roles}
    for role, key in keys.items():
        root.signed.add_key(key.public_key, role)
    root.sign(keys["root"])
    with TemporaryDirectory(prefix="delta-test-", dir=home) as tmp:
        work = Path(tmp)
        bootstrap = work / "root.json"
        bootstrap.write_bytes(root.to_bytes())
        repos = {name: work/name for name in ("prior", "current", "invalid")}
        for path in repos.values():
            path.mkdir()
        prior = _copy_targets(before, repos["prior"] / "targets")
        sign(repos["prior"], prior, 1, keys, expiry)
        old = rows(before)
        targets = repos["current"] / "targets"
        current = _copy_targets(after, targets)
        deltas = {}
        for filename, row in rows(after).items():
            if platform and row["platform"] != platform or product and row["product"] != product:
                continue
            base = old[filename]
            name = m20_delta.name(base["artifact_id"], row["artifact_id"])
            patch = m20_delta.build(before/filename, base, after/filename, row)
            if mutate:
                patch = mutate(filename, patch)
            if patch is None:
                continue
            info = TargetFile.from_data(name, patch, ["sha256"])
            target = targets / info.get_prefixed_paths()[0]
            target.write_bytes(patch)
            current[name] = info
            deltas[filename] = target
        sign(repos["current"], current, 2, keys, expiry)
        sign(repos["invalid"], current, 3, keys, expiry, invalid=True)
        with HTTPServer(("127.0.0.1", 0), Routed) as server:
            server.repositories = repos
            server.requests = []
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{server.server_port}/"
                yield dict(root=bootstrap, requests=server.requests, deltas=deltas, targets=targets,
                           **{key: base + key + "/" for key in repos})
            finally:
                server.shutdown()
                thread.join()
