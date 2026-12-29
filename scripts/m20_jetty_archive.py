"""Pack a trusted, verified Jetty editor directory or check a pinned archive offline."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tarfile
from tempfile import TemporaryDirectory
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import m20_archive as archive

SOURCE = {
    "linux-x64": "7d9f1571be5a994f01aa9f7ded612982955ecdb8",
    "windows-x64": "1d2f1b26214159e152ec9ca6b48e1175eb7cff01",
}
SUFFIX = {"windows-x64": ".zip", "linux-x64": ".tar.gz"}
SCHEMA = "b3d.jetty.files.1"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(path):
    archive._reject_link(path)
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def extent(platform):
    ext = ".exe" if platform == "windows-x64" else ""
    return ("b3d" + ext, "editor/b3d-editor" + ext,
            "editor/.runtime/game/build/b3d-game.exe", "editor/.runtime/game/build/b3d-island" + ext)


def check_native_paths(path):
    # Native shader builds previously retained a developer's absolute Python path.
    data = path.read_bytes().replace(b"\x00", b"").lower().replace(b"\\", b"/")
    for base in (Path.home(), Path(__file__).resolve().parents[1]):
        prefix = base.as_posix().lower().rstrip("/") + "/"
        require(prefix.encode() not in data, f"Local build path in {path.name}")


def collect(root, platform):
    archive._reject_link(root)
    entry, *native = extent(platform)
    files = {}
    for name in (entry, "two_worlds.py", "START.md"):
        path = root / name
        archive._reject_link(path)
        require(path.is_file(), f"Missing {name}")
        files[name] = (path, 0o755 if name == entry else 0o644, "jetty")
    editor = archive._collect(root / "editor", "editor", {
        "python_editor": True, "executables": [name.removeprefix("editor/") for name in native]})
    for name, item in editor.items():
        require(name in {"b3d-editor", "b3d-editor.exe"} or
                name.startswith(("b3d/", "game/editor/", "python/", ".runtime/game/build/")),
                f"Unexpected editor file {name}")
        require(not name.endswith((".pyc", ".pyo", ".sqlite", ".log")) and
                "site-packages" not in name.split("/"), f"Unwanted editor file {name}")
        if platform == "linux-x64":
            path, _, component = item
            item = (path, 0o755 if path.stat().st_mode & 0o100 else 0o644, component)
        files["editor/" + name] = item
    for name in extent(platform):
        check_native_paths(files[name][0])
    if platform == "linux-x64":
        for name in extent(platform):
            require(files[name][0].stat().st_mode & 0o100, f"Not executable {name}")
    else:
        require("editor/python/python.exe" in files, "Missing bundled Python")
    archive._names(files)
    return files


def row(name, mode, size, sha):
    return dict(path=name, mode=f"{mode:04o}", size=size, sha256=sha)


def inventory(files):
    return [row(r["path"], r["mode"], r["size"], r["sha256"]) for r in archive._inventory(files)]


def filename(platform):
    return "b3d-editor-" + platform + SUFFIX[platform]


def verify(folder, platform, pin, root=None):
    archive._reject_link(folder)
    index = folder / "files.json"
    require(digest(index) == pin, "Inventory digest mismatch")
    record = json.loads(index.read_bytes())
    name = filename(platform)
    path = folder / name
    sha = digest(path)
    require(record == dict(schema=SCHEMA, source=SOURCE[platform], archive=name, archive_sha256=sha,
                           files=record["files"]), "Archive identity mismatch")
    rows = [row(n, mode, size, hashlib.file_digest(stream, "sha256").hexdigest())
            for n, mode, stream, size in archive._members(path, platform)]
    require(rows == record["files"], "Archive member mismatch")
    archive._names(r["path"] for r in rows)
    names = {r["path"]: r for r in rows}
    require({n for n in names if not n.startswith("editor/")} ==
            {extent(platform)[0], "START.md", "two_worlds.py"}, "Unexpected package layout")
    for n in extent(platform):
        require(names[n]["mode"] == "0755", f"Not executable {n}")
    if root:
        require(inventory(collect(root, platform)) == rows, "Installed files differ")
    return dict(platform=platform, archive=name, size=path.stat().st_size, archive_sha256=sha,
                inventory_sha256=pin, members=len(rows), unpacked_bytes=sum(r["size"] for r in rows),
                executables={n: names[n]["sha256"] for n in extent(platform)},
                examples={n: names[n]["sha256"] for n in ("two_worlds.py", "START.md")})


def pack(folder, platform, root):
    folder.mkdir(parents=True, exist_ok=True)
    archive._reject_link(folder)
    require(not folder.resolve().is_relative_to((root / "editor").resolve()), "Output in editor")
    name = filename(platform)
    require(not (folder / name).exists() and not (folder / "files.json").exists(),
            "Choose a fresh archive destination")
    files = collect(root, platform)
    rows = inventory(files)
    with TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp)
        archive._write(stage / name, files, [dict(r, mode=int(r["mode"], 8)) for r in rows], platform)
        record = dict(schema=SCHEMA, source=SOURCE[platform], archive=name,
                      archive_sha256=digest(stage / name), files=rows)
        index = stage / "files.json"
        index.write_bytes(archive._json(record))
        pin = digest(index)
        verify(stage, platform, pin, root)
        for item in (name, "files.json"):
            with (stage / item).open("rb") as src, (folder / item).open("xb") as dst:
                shutil.copyfileobj(src, dst)
    return verify(folder, platform, pin)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("pack", "verify"))
    parser.add_argument("--platform", required=True, choices=SUFFIX)
    parser.add_argument("--output", required=True, type=Path, help="Archive and files.json directory")
    parser.add_argument("--root", type=Path, help="Approved unpacked directory beside editor/")
    parser.add_argument("--inventory-sha256", help="Independently trusted files.json digest")
    args = parser.parse_args()
    try:
        if args.action == "pack":
            require(args.root and not args.inventory_sha256, "Pack needs --root and no inventory")
            result = pack(args.output, args.platform, args.root)
        else:
            require(args.inventory_sha256, "Verify needs --inventory-sha256")
            result = verify(args.output, args.platform, args.inventory_sha256.lower(), args.root)
        print(json.dumps(dict(success=True, source=SOURCE[args.platform], external_distribution=False,
                              action=args.action, result=result)))
    except (OSError, ValueError, KeyError, TypeError, EOFError, tarfile.TarError, zipfile.BadZipFile) as exc:
        print(json.dumps(dict(success=False, error=str(exc))))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
