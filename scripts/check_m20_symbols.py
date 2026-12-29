"""以獨立 b3d-install 目標核對私有符號、建置鎖與拒絕條件。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20_archive
from scripts.m20_symbols import digest, require, tool


def test(build, workspace):
    windows = os.name == "nt"
    platform = "windows-x64" if windows else "linux-x64"
    name = "b3d-install.exe" if windows else "b3d-install"
    symbol = build/"private-symbols"/("b3d-install.pdb" if windows else "b3d-install.debug")
    payload = workspace/"payload"
    payload.mkdir()
    binary = payload/name
    shutil.copy2(build/name, binary)
    capabilities = json.loads(subprocess.check_output([binary, "capabilities"], timeout=30))
    require(capabilities["platform"] == platform and "game.install.inspect" in capabilities["operations"],
            "INSTALLER_UNAVAILABLE")
    contents = binary.read_bytes()
    for path in (ROOT, build, Path.home()):
        for spelling in (str(path), path.as_posix()):
            require(all(spelling.encode(c) not in contents for c in ("utf8", "utf-16-le")), "BUILD_PATH_LEAK")
    lines = (tool("llvm-pdbutil", "dump", "-l", symbol) if windows
             else tool("readelf", "-wL", symbol))
    require("install.cpp" in lines, "SOURCE_LINES_MISSING")

    # A one-member archive exercises the production manifest format, not a full release.
    archive = workspace/("probe.zip" if windows else "probe.tar.gz")
    record = m20_archive.pack(payload, archive, "server", platform, {"fixture": "installer-only"})
    manifest = m20_archive.verify(archive, record)
    path = payload/"manifest.json"
    path.write_bytes(m20_archive._json(manifest))
    store = workspace/"private"
    store.mkdir(mode=0o700)
    rejected = []

    def invoke(action, *, source=symbol, exe=binary, pin=record["manifest_digest"], receipt=None,
               output=store, reject=None):
        args = [sys.executable, "-B", ROOT/"scripts/m20_symbols.py", action, "--manifest", path,
                "--manifest-sha256", pin, "--member", name, "--binary", exe, "--store", output]
        args.extend(["--symbol", source] if action == "archive" else ["--receipt-sha256", receipt])
        proc = subprocess.run(args, capture_output=True, timeout=90)
        reply = json.loads(proc.stdout)
        if reject:
            require(proc.returncode == 1 and not reply["success"] and reply["error"] == reject, str(reply))
            rejected.append(reject)
        else:
            require(proc.returncode == 0 and reply["success"], str(reply))
            return reply["result"]

    invoke("archive", pin="0"*64, reject="MANIFEST_MISMATCH")
    invoke("archive", exe=path, reject="BINARY_MISMATCH")
    wrong = workspace/("other.pdb" if windows else "other.debug")
    shutil.copyfile(symbol, wrong)
    invoke("archive", source=wrong, reject="PDB_PATH" if windows else "DEBUGLINK_MISMATCH")
    require(not list(store.rglob("receipt.json")), "INVALID_PUBLICATION")
    archived = invoke("archive")
    receipt = archived["receipt_sha256"]
    require(invoke("verify", receipt=receipt) == archived, "RECEIPT_CHANGED")
    invoke("archive", reject="ALREADY_ARCHIVED")
    invoke("verify", receipt="0"*64, reject="RECEIPT_MISMATCH")
    copy = store/archived["build_id"]/platform/archived["binary_sha256"]/symbol.name
    with copy.open("ab") as stream:
        stream.write(b"broken")
    invoke("verify", receipt=receipt, reject="SYMBOL_MISMATCH")
    require(digest(symbol.read_bytes()) == archived["symbol_sha256"], "ORIGINAL_CHANGED")
    require(m20_archive.verify(archive, record) == manifest, "ARTIFACT_CHANGED")
    leak = workspace/"leak"
    leak.mkdir()
    shutil.copyfile(symbol, leak/symbol.name)
    try:
        m20_archive.pack(leak, workspace/"invalid", "server", platform, {})
    except ValueError as exc:
        require("Excluded package input" in str(exc), "UNRELATED_FAILURE")
        rejected.append("PRIVATE_FILE_EXCLUDED")
    else:
        raise ValueError("PRIVATE_SYMBOL_PACKAGED")
    return dict(scope="installer-only fixture", source_lines=True, capabilities=True,
                binary_matched=True, archive_unchanged=True, record=archived, rejected=rejected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix="m20-symbols-") as folder:
        result = test(args.build.resolve(strict=True), Path(folder))
    with args.output.open("x", encoding="utf8", newline="\n") as target:
        print(json.dumps(result, indent=2), file=target)
    print(args.output, result["record"]["build_id"])
