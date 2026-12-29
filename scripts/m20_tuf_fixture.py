"""僅在系統暫存目錄建立本機 M20 測試倉。私鑰不離開程序。"""
import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import shutil
import tempfile

from securesystemslib.signer import CryptoSigner
from tuf.api.metadata import Metadata, MetaFile, Root, Snapshot, TargetFile, Targets, Timestamp


BASE = Path(__file__).resolve().parents[1] / ".runtime/m20"
RELEASES = ("graphics", "harbor", "beacon")
MATRIX = {(p, os) for p in ("editor", "player", "server", "sdk")
          for os in ("linux-x64", "windows-x64")}


def _copy_targets(source, destination):
    destination.mkdir()
    index = (source / "index.json").read_bytes()
    descriptor = TargetFile.from_data("index.json", index, ["sha256"])
    (destination / descriptor.get_prefixed_paths()[0]).write_bytes(index)
    entries = {"index.json": descriptor}
    rows = json.loads(index)["packages"]
    if len(rows) != len(MATRIX) or {(p["product"], p["platform"]) for p in rows} != MATRIX:
        raise ValueError(f"發行組缺少完整八包矩陣：{source}")
    for package in rows:
        name = package["filename"]
        path = source / name
        if not re.fullmatch(r"b3d-[a-z]+-(?:windows-x64\.zip|linux-x64\.tar\.gz)", name) or (
                path.resolve() != path or name in entries):
            raise ValueError(f"封裝檔名無效或重複：{name}")
        if not re.fullmatch("[a-f0-9]{64}", package["artifact_id"]):
            raise ValueError(f"封裝摘要格式無效：{name}")
        target = TargetFile(package["size"], {"sha256": package["artifact_id"]}, name)
        local = destination / target.get_prefixed_paths()[0]
        shutil.copyfile(path, local)
        with local.open("rb") as stream:
            target.verify_length_and_hashes(stream)
        entries[name] = target
    return entries


def _repository(repository, source, version, signers, root, now, fault=None):
    metadata = repository / "metadata"
    metadata.mkdir(parents=True)
    (metadata / "1.root.json").write_bytes(root)
    entries = _copy_targets(source, repository / "targets")
    if fault in ("wrong_size", "wrong_digest"):
        player = entries["b3d-player-windows-x64.zip"]
        if fault == "wrong_size":
            player.length += 1
        else:
            old_path = repository / "targets" / player.get_prefixed_paths()[0]
            player.hashes["sha256"] = "0" * 64
            old_path.rename(repository / "targets" / player.get_prefixed_paths()[0])
    expires = now + timedelta(hours=2)
    targets = Metadata(Targets(version=version, expires=expires, targets=entries))
    targets.sign(signers["targets"])
    payload = targets.to_bytes()
    (metadata / f"{version}.targets.json").write_bytes(payload)
    snapshot = Metadata(Snapshot(version=version, expires=expires, meta={
        "targets.json": MetaFile.from_data(version, payload, ["sha256"])}))
    snapshot.sign(signers["snapshot"])
    payload = snapshot.to_bytes()
    (metadata / f"{version}.snapshot.json").write_bytes(payload)
    if fault == "expired":
        expires = now - timedelta(minutes=1)
    timestamp = Metadata(Timestamp(version=version, expires=expires,
                                  snapshot_meta=MetaFile.from_data(version, payload, ["sha256"])))
    if fault != "unsigned":
        timestamp.sign(signers["timestamp"])
    if fault == "invalid":
        # 簽署後改動到期時間，保留有效格式與已授權的簽署者識別。
        timestamp.signed.expires = expires + timedelta(minutes=1)
    (metadata / "timestamp.json").write_bytes(timestamp.to_bytes())


def create_fixture(*, mismatches=False, parent=None):
    """回傳 path、root、repositories。呼叫端用完可刪除 path 下整份測試資料。"""
    now = datetime.now(timezone.utc).replace(microsecond=0)
    root = Metadata(Root(expires=now + timedelta(hours=3), consistent_snapshot=True))
    signers = {role: CryptoSigner.generate_ed25519() for role in root.signed.roles}
    for role, signer in signers.items():
        root.signed.add_key(signer.public_key, role)
    root.sign(signers["root"])
    public_root = root.to_bytes()
    work = Path(tempfile.mkdtemp(prefix="b3d-m20-tuf-", dir=parent)).resolve()
    try:
        bootstrap = work / "bootstrap/root.json"
        bootstrap.parent.mkdir()
        bootstrap.write_bytes(public_root)
        repos = {}
        extra = ("wrong_size", "wrong_digest") if mismatches else ()
        for name in (*RELEASES, "unsigned", "invalid", "expired", *extra):
            fault = None if name in RELEASES else name
            version = 4 if fault else RELEASES.index(name) + 1
            source = BASE / ("beacon" if fault else name) / "packages"
            _repository(work / name, source, version, signers, public_root, now, fault)
            repos[name] = str(work / name)
        return {"path": str(work), "root": str(bootstrap), "repositories": repos}
    except BaseException:
        shutil.rmtree(work)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mismatches", action="store_true", help="另建封裝長度與摘要不符的兩個測試倉")
    print(json.dumps(create_fixture(mismatches=parser.parse_args().mismatches)))
