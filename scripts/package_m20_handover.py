"""將兩個已核對的專服管理器封裝為本機預覽，不改動既有包。"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20_archive as archive


def check(condition, label):
    if not condition:
        raise ValueError(label)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def product(source, destination, system, fleet=False):
    build = source / system
    report = build / "report.json"
    data = json.loads(report.read_bytes())
    capabilities = data["capabilities"]
    platform = system + "-x64"
    name_prefix = "b3d-fleet" if fleet else "b3d-handover"
    if fleet:
        check(data["target"] == platform and "m20_fleet.py" in data["inputs"], "Wrong fleet target")
    else:
        check(capabilities["platform"] == platform and capabilities["frozen"], "Wrong controller target")
    check(data["passed"] and capabilities["publication"] is False, "Expected local-only controller")
    lock = ROOT / "scripts/requirements-m20-handover.txt"
    check(sha(lock) == data["requirements_sha256"], "Changed requirements")
    check(sha(ROOT / "scripts/build_m20_handover.py") == data["script_sha256"], "Changed builder")
    for name, expected in data["inputs"].items():
        archive._validate_name(name)
        check(sha(ROOT / "b3d" / name) == expected, name)
    folder = build / "dist" / name_prefix
    windows = system == "windows"
    entry = name_prefix + (".exe" if windows else "")
    files = data["files"]
    check(files[entry] == data["executable_sha256"], "Changed entry point")
    check(any(key.startswith("licenses/") for key in files), "Missing licenses")
    entries = {}
    for name in files:
        archive._validate_name(name)
        path = folder / name
        check(path.resolve(strict=True).is_relative_to(folder.resolve()), name)
        entries[name_prefix + "/" + name] = (path, 0o755 if name == entry else 0o644, "controller")
    guide = "M20_FLEET_PORTABLE.md" if fleet else "M20_HANDOVER_PORTABLE.md"
    for name, path in (("build.json", report), (lock.name, lock),
                       ("README.md", ROOT / "docs/game" / guide)):
        check(name not in files, name)
        entries[name_prefix + "/" + name] = (path, 0o644, "docs")
    archive._names(entries)
    rows = archive._inventory(entries)
    target = destination / (name_prefix + "-" + platform + (".zip" if windows or fleet else ".tar.gz"))
    # Both fleet products use the ZIP codec, preserving Unix execute bits.
    codec = "windows-x64" if fleet else platform
    archive._write(target, entries, rows, codec)
    seen = {}
    for name, mode, stream, size in archive._members(target, codec):
        check(name not in seen, name)
        seen[name] = mode, size, hashlib.sha256(stream.read()).hexdigest()
    check(seen == {r["path"]: (r["mode"], r["size"], r["sha256"]) for r in rows}, "Archive mismatch")
    for name, expected in files.items():
        check(seen[name_prefix + "/" + name][2] == expected, name)
    return target.name, dict(files=len(rows), size=target.stat().st_size, sha256=sha(target),
                             executable_sha256=files[entry], build_sha256=sha(report))


def pack(source, output, fleet=False):
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        destination = Path(scratch) / ("fleet" if fleet else "handover")
        destination.mkdir()
        products = dict(product(source, destination, system, fleet) for system in ("windows", "linux"))
        report = {"scope": "local preview", "external_distribution": False, "products": products}
        (destination / "manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        lines = [f"{sha(path)}  {path.name}\n" for path in sorted(destination.iterdir())]
        (destination / "SHA256SUMS").write_text("".join(lines), encoding="ascii", newline="\n")
        destination.rename(output)
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fleet", action="store_true")
    args = parser.parse_args()
    pack(args.source.resolve(), args.output.resolve(), args.fleet)
