"""Verify an offline preview against a separately trusted digest, without extracting or running it."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from zipfile import ZipFile


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def editor_example(guide):
    """Extract the documented CLI example without executing any archive code."""
    if "two_worlds.py" not in guide:
        return None
    blocks = re.findall(r"^```python\n(.*?)^```[ \t]*$", guide.replace("\r\n", "\n"), re.M | re.S)
    require(len(blocks) == 1 and blocks[0].strip(), "expected one Python example in EDITOR.md")
    return blocks[0].encode("utf8")


def digest(stream):
    h = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def verify(path, pin):
    with path.open("rb") as raw:
        require(digest(raw) == pin.lower(), "offline ZIP digest mismatch")
        with ZipFile(raw) as archive:
            names = set(archive.namelist())
            require(len(names) == len(archive.infolist()), "duplicate ZIP entry")
            manifest = archive.read("SHA256SUMS").decode("utf8").splitlines()
            hashes = {}
            for line in manifest:
                value, separator, name = line.partition("  ")
                require(separator and re.fullmatch("[0-9a-f]{64}", value) and name not in hashes,
                        "invalid or duplicate checksum")
                hashes[name] = value
            require(set(hashes) == names - {"SHA256SUMS"}, "checksum inventory differs")
            for name, value in hashes.items():
                with archive.open(name) as entry:
                    require(digest(entry) == value, f"checksum mismatch: {name}")

            summary = json.loads(archive.read("docs/game/M20_PREVIEW.json"))
            rid = summary["release_id"]
            require(re.fullmatch("[0-9a-f]{64}", rid), "invalid release ID")
            prefix = f"dist/B3D-M20-preview-{rid[:8]}/"
            index_path = prefix + "index.json"
            index = json.loads(archive.read(index_path))
            require(index["release_id"] == rid and summary["external_distribution"] is False
                    and index["external_distribution"] is False, "expected matching local previews")
            require(summary["evidence_sha256"]["packages/index.json"] == hashes[index_path],
                    "index differs from QA report")
            expected = {(p, os): f"b3d-{p}-{os}" + (".zip" if os == "windows-x64" else ".tar.gz")
                        for p in ("player", "server", "editor", "sdk") for os in ("windows-x64", "linux-x64")}
            require(len(index["packages"]) == 8 and {
                (p["product"], p["platform"]): p["filename"] for p in index["packages"]
            } == expected, "expected four products on both platforms")
            packages = {p["filename"]: p["artifact_id"] for p in index["packages"]}
            require(packages == summary["artifacts"] == {f: hashes[prefix + f] for f in expected.values()},
                    "product digests differ")
            files = {"README.txt", "scripts/m20_host.ps1", "scripts/m20_host.sh",
                     "scripts/m20_host_json.awk", "docs/game/M20_HOST.md", "docs/game/M20_PREVIEW.json",
                     index_path, "SHA256SUMS"} | {prefix + f for f in expected.values()}
            if "PLAY.md" in names:
                files.add("PLAY.md")
                require(rid.encode() in archive.read("PLAY.md"), "wrong play guide")
            if "EDITOR.md" in names:
                files.add("EDITOR.md")
                editor = archive.read("EDITOR.md").decode("utf8")
                require(rid in editor and all(name in editor for (product, _), name in expected.items()
                                                if product == "editor"), "wrong editor CLI guide")
                example = editor_example(editor)
                if example is not None:
                    files.add("two_worlds.py")
                    require("two_worlds.py" in names and archive.read("two_worlds.py") == example,
                            "editor example differs from its guide")
            machine = "docs/game/M20_MACHINE.md" in names
            if machine:
                files.update({"docs/game/M20_MACHINE.md", "scripts/m20_machine.sh", "scripts/m20_machine.ps1"})
                instructions = archive.read("docs/game/M20_MACHINE.md")
                require(rid.encode() in instructions and instructions.count(hashes[index_path].encode()) == 2
                        and instructions.count(index_path.encode()) == 2, "wrong machine inventory guide")
                require(b"\r" not in archive.read("scripts/m20_machine.sh"), "expected Linux line endings")
            require(files == names, "unexpected or missing files")
            guide = archive.read("docs/game/M20_HOST.md").split("## 本機實測".encode(), 1)[0]
            require(guide.count(hashes[index_path].encode()) >= 2 and prefix.rstrip("/").encode() in guide,
                    "offline commands reference the wrong build")
            return dict(release_id=rid, archive_sha256=pin.lower(), index_sha256=hashes[index_path],
                        products=len(packages), checked_files=len(hashes), play_guide="PLAY.md" in names,
                        machine_tools=machine)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--sha256", required=True, help="Trusted SHA-256 obtained separately")
    args = parser.parse_args()
    print(json.dumps(verify(args.archive, args.sha256), indent=2))
