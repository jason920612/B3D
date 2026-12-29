"""將與原封二進位檔相符的符號存入私有 build_id 目錄，或從交付摘要複驗。"""
from argparse import ArgumentParser
from binascii import crc32
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory


def require(ok, code):
    if not ok:
        raise ValueError(code)


def digest(data):
    return sha256(data).hexdigest()


def tool(name, *args):
    command = shutil.which(name)
    require(command, "MISSING_TOOL_" + name)
    result = subprocess.run([command, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=60, env={**os.environ, "LC_ALL": "C"})
    require(result.returncode == 0, "INVALID_FORMAT_" + name)
    return result.stdout.decode("utf8", errors="replace")


def field(data, key):
    values = re.findall(r"^\s*" + re.escape(key) + r":\s+(.+?)\s*$", data, re.M)
    require(len(values) == 1, "INVALID_" + key)
    return values[0]


def pdb_id(binary, symbol):
    pe = tool("llvm-readobj", "--coff-debug-directory", binary)
    pdb = tool("llvm-pdbutil", "dump", "-summary", symbol)
    require(field(pe, "Format") == "COFF-x86-64" and field(pe, "PDBSignature") == "0x53445352",
            "UNSUPPORTED_PE")
    require(field(pe, "PDBFileName") == symbol.name, "PDB_PATH")
    guid = field(pe, "PDBGUID").lower()
    age = int(field(pe, "PDBAge"))
    require(guid == field(pdb, "GUID").lower() and age == int(field(pdb, "Age")), "PDB_MISMATCH")
    require(field(pdb, "Has Debug Info") == "true" and field(pdb, "Is stripped") == "false",
            "PDB_STRIPPED")
    return dict(format="CodeView", guid=guid, age=age)


def elf_id(binary, symbol):
    exe = tool("readelf", "-W", "-h", "-S", "-n", binary)
    dbg = tool("readelf", "-W", "-h", "-S", "-n", symbol)
    for image in (exe, dbg):
        require("X86-64" in field(image, "Machine") and "little endian" in field(image, "Data"),
                "UNSUPPORTED_ELF")
    ids = re.findall(r"Build ID: ([0-9a-f]+)", exe)
    require(len(ids) == 1 and ids == re.findall(r"Build ID: ([0-9a-f]+)", dbg), "ELF_MISMATCH")
    require(not re.search(r"\]\s+\.z?debug_", exe) and
            all(re.search(r"\]\s+\.debug_" + name + r"\s+PROGBITS", dbg) for name in ("line", "info")),
            "DWARF_NOT_SPLIT")
    # Read the actual section bytes, not readelf's printable rendering.
    row = re.search(r"\]\s+\.gnu_debuglink\s+PROGBITS\s+\S+\s+(\w+)\s+(\w+)", exe)
    require(row, "MISSING_DEBUGLINK")
    offset, size = (int(n, 16) for n in row.groups())
    with binary.open("rb") as stream:
        stream.seek(offset)
        link = stream.read(size)
    name = symbol.name.encode("ascii") + b"\0"
    expected = name + b"\0" * (-len(name) % 4) + crc32(symbol.read_bytes()).to_bytes(4, "little")
    require(link == expected, "DEBUGLINK_MISMATCH")
    return dict(format="DWARF", elf_build_id=ids[0], debuglink_crc32=link[-4:][::-1].hex())


def inspect(binary, symbol, platform):
    require(symbol.is_file() and not symbol.is_symlink(), "MISSING_SYMBOL")
    require(re.fullmatch(r"[a-zA-Z0-9_-]+\.(pdb|debug)", symbol.name), "SYMBOL_NAME")
    if platform == "windows-x64":
        require(symbol.suffix == ".pdb", "EXPECTED_PDB")
        return pdb_id(binary, symbol)
    require(platform == "linux-x64" and symbol.suffix == ".debug", "EXPECTED_DEBUG")
    return elf_id(binary, symbol)


def context(manifest, pin, member, binary):
    raw = manifest.read_bytes()
    require(digest(raw) == pin, "MANIFEST_MISMATCH")
    data = json.loads(raw)
    require(data["manifest_version"] == 1 and re.fullmatch("[0-9a-f]{64}", data["build_id"]),
            "INVALID_BUILD")
    require(data["platform"] in ("windows-x64", "linux-x64") and
            data["product"] in ("editor", "sdk", "server", "player"), "INVALID_PRODUCT")
    require(not any(f["path"].lower().endswith((".pdb", ".debug")) for f in data["files"]),
            "PRIVATE_PAYLOAD")
    matches = [f for f in data["files"] if f["path"] == member]
    require(len(matches) == 1 and matches[0]["component"] == data["product"], "INVALID_MEMBER")
    require(not binary.is_symlink() and binary.is_file() and
            digest(binary.read_bytes()) == matches[0]["sha256"], "BINARY_MISMATCH")
    return dict(version=1, build_id=data["build_id"], product=data["product"], platform=data["platform"],
                member=member, binary_sha256=matches[0]["sha256"], manifest_sha256=pin)


def entry(store, record):
    root = store.resolve(strict=True)
    project = Path(__file__).resolve().parents[1]
    require(root.is_dir() and (not root.is_relative_to(project) or root.is_relative_to(project/".runtime")),
            "USE_PRIVATE_STORE")
    require(os.name == "nt" or (root.stat().st_uid == os.getuid() and root.stat().st_mode & 0o077 == 0),
            "PRIVATE_DIRECTORY_REQUIRED")
    folder = root / record["build_id"] / record["platform"] / record["binary_sha256"]
    require(folder.resolve() == folder, "INVALID_STORE_PATH")
    return folder


def collect(args):
    base = context(args.manifest, args.manifest_sha256, args.member, args.binary)
    dest = entry(args.store, base)
    if args.action == "archive":
        require(not dest.exists(), "ALREADY_ARCHIVED")
        require(not args.symbol.is_symlink() and args.symbol.is_file(), "MISSING_SYMBOL")
        require(not dest.is_relative_to(args.manifest.resolve().parent), "STORE_INSIDE_PRODUCT")
        dest.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with TemporaryDirectory(dir=dest.parent) as tmp:
            candidate = Path(tmp)/"entry"
            candidate.mkdir(mode=0o700)
            symbol = candidate/args.symbol.name
            shutil.copyfile(args.symbol, symbol)
            if os.name != "nt":
                symbol.chmod(0o600)
            identity = inspect(args.binary, symbol, base["platform"])
            require(digest(args.binary.read_bytes()) == base["binary_sha256"], "BINARY_CHANGED")
            event = dict(**base, identity=identity, symbol=symbol.name, symbol_sha256=digest(symbol.read_bytes()))
            receipt = (json.dumps(event, sort_keys=True, indent=2) + "\n").encode()
            (candidate/"receipt.json").write_bytes(receipt)
            candidate.rename(dest)
    else:
        receipt = (dest/"receipt.json").read_bytes()
        require(digest(receipt) == args.receipt_sha256, "RECEIPT_MISMATCH")
        event = json.loads(receipt)
        require(all(event.get(k) == v for k, v in base.items()), "WRONG_BUILD")
        require(re.fullmatch(r"[a-zA-Z0-9_-]+\.(pdb|debug)", event["symbol"]), "SYMBOL_NAME")
        symbol = dest/event["symbol"]
        require(not symbol.is_symlink() and digest(symbol.read_bytes()) == event["symbol_sha256"],
                "SYMBOL_MISMATCH")
        require(inspect(args.binary, symbol, base["platform"]) == event["identity"], "IDENTITY_MISMATCH")
    return dict(**event, receipt_sha256=digest(receipt))


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="action")
    for action in ("archive", "verify"):
        command = commands.add_parser(action)
        for name in ("manifest", "binary", "store"):
            command.add_argument("--" + name, required=True, type=Path)
        command.add_argument("--manifest-sha256", required=True)
        command.add_argument("--member", required=True)
        if action == "archive":
            command.add_argument("--symbol", required=True, type=Path)
        else:
            command.add_argument("--receipt-sha256", required=True)
    args = parser.parse_args()
    try:
        result = collect(args)
    except (OSError, KeyError, TypeError, ValueError, subprocess.TimeoutExpired) as exc:
        code = str(exc) if isinstance(exc, ValueError) and re.fullmatch(r"[A-Za-z0-9_ -]+", str(exc)) else "INVALID_INPUT"
        print(json.dumps(dict(success=False, error=code)))
        return 1
    print(json.dumps(dict(success=True, result=result)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
