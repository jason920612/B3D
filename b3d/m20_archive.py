"""Offline M20 candidates. No signing, publishing, or channel mutation."""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tarfile
import tempfile
import unicodedata
import zipfile
import zlib
from contextlib import contextmanager

GAME = Path(__file__).resolve().parents[1] / "game"
CHUNK = 4 * 1024 * 1024
STAMPTIME = "1980-01-01T00:00:00Z"
UPSTREAM = {
    "nlohmann": ("vendor/nlohmann", "3.11.3", "https://github.com/nlohmann/json/releases/tag/v3.11.3",
                 "86b998c792894ccb911a1cb7994f7a9652894e7a094c0b5e45be2f553f45cf14",
                 "9bea4c8066ef4a1c206b2be5a36302f8926f7fdc6087af5d20b417d0cf103ea6"),
    "lua": ("play/graph/lua", "5.4.8", "https://www.lua.org/ftp/lua-5.4.8.tar.gz",
            "09165b62a51381eaf9921252e08b577f95902b659378b6a6cf9bc561ec3698a6",
            "ca0c6bdb5a76be3206dfaf822eb46933e836db539a3eef52d73aa6283a2ac539"),
}


def _json(data):
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                       separators=(",", ":")) + "\n").encode()


def _digest(data):
    return hashlib.sha256(data).hexdigest()


# Pin the same Windows component rules for all supported host and Python versions.
_DEVICES = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + digit for prefix in ("COM", "LPT") for digit in "123456789\u00b9\u00b2\u00b3"
}


def valid_component(part):
    return (bool(part) and not part.endswith((" ", "."))
            and part.partition(".")[0].rstrip(" ").upper() not in _DEVICES
            and not any(c in '<>:"/\\|?*' or ord(c) < 32 for c in part))


def _validate_name(name):
    if not all(map(valid_component, name.split("/"))):
        raise ValueError(f"Unsafe archive path: {name!r}")


def _names(paths):
    # Also detect conflicting directory names, including implicit parents.
    seen = {}
    files = set()
    for name in paths:
        _validate_name(name)
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            part = "/".join(parts[:i])
            key = unicodedata.normalize("NFC", part).casefold()
            if key in files or (key in seen and (part != seen[key] or i == len(parts))):
                raise ValueError(f"Archive path collision: {part}")
            seen[key] = part
        files.add(key)


def _reject_link(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Link or reparse point: {path}")


def _collect(root, product, metadata):
    _reject_link(root)
    files = {}
    allow_python = product == "editor" and metadata.get("python_editor") is True
    executables = set(metadata.get("executables", []))

    def visit(folder):
        for child in folder.iterdir():
            _reject_link(child)
            name = child.relative_to(root).as_posix()
            leaf = child.name.casefold()
            if (name.casefold() in {"manifest.json", "notice.md", "notices"}
                    or leaf in {".git", ".svn", ".hg", "__pycache__", ".cache", ".ssh", ".aws",
                                "credentials", "id_rsa", "id_ed25519", "blender", "blender.exe"}
                    or leaf.startswith(".env")
                    or leaf.endswith((".pdb", ".debug", ".pem", ".key", ".pfx", ".p12", ".dmp", ".ilk"))
                    or (not allow_python and (leaf.startswith("python") or
                                              leaf.endswith((".py", ".pyc", ".pyd", ".pyw"))))):
                raise ValueError(f"Excluded package input: {name}")
            if child.is_dir():
                visit(child)
                continue
            if not child.is_file():
                raise ValueError(f"Not a regular file: {name}")
            with child.open("rb") as stream:
                magic = stream.read(4)
            executable = (name in executables or leaf.endswith(".exe") or
                          magic.startswith((b"\x7fELF", b"#!")))
            files[name] = (child, 0o755 if executable else 0o644, product)
    visit(root)
    if not files or executables - files.keys():
        raise ValueError("Empty product or missing executable")
    _names(files)
    return files


def _write(path, files, rows, platform):
    if platform == "windows-x64":
        with zipfile.ZipFile(path, "w") as archive:
            for row in rows:
                name = row["path"]
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = (stat.S_IFREG | row["mode"]) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                info.file_size = row["size"]
                with _open(files[name][0]) as src, archive.open(info, "w") as dst:
                    shutil.copyfileobj(src, dst, CHUNK)
    else:
        with path.open("wb") as dst, gzip.GzipFile(filename="", fileobj=dst, mode="wb",
                                                  compresslevel=6, mtime=0) as stream:
            with tarfile.open(fileobj=stream, mode="w|", format=tarfile.PAX_FORMAT) as archive:
                for row in rows:
                    name = row["path"]
                    info = tarfile.TarInfo(name)
                    info.size = row["size"]
                    info.mode = row["mode"]
                    with _open(files[name][0]) as src:
                        archive.addfile(info, src)


def _outer(path):
    chunks = []
    digest = hashlib.sha256()
    with path.open("rb") as src:
        while data := src.read(CHUNK):
            chunks.append(dict(offset=src.tell() - len(data), size=len(data), sha256=_digest(data)))
            digest.update(data)
        return dict(artifact_id=digest.hexdigest(), size=src.tell(), chunks=chunks)


def _members(path, platform):
    if platform == "windows-x64":
        with zipfile.ZipFile(path) as archive:
            for info in archive.infolist():
                mode = info.external_attr >> 16
                if not stat.S_ISREG(mode) or info.orig_filename != info.filename:
                    raise ValueError(f"Invalid ZIP member: {info.filename}")
                with archive.open(info) as stream:
                    yield info.filename, stat.S_IMODE(mode), stream, info.file_size
    else:
        with tarfile.open(path, "r|gz") as archive:
            for info in archive:
                if info.type != tarfile.REGTYPE or info.sparse is not None:
                    raise ValueError(f"Invalid TAR member: {info.name}")
                with archive.extractfile(info) as stream:
                    yield info.name, info.mode, stream, info.size


def _matrix(product, platform):
    if product not in ("player", "editor", "sdk", "server") or platform not in ("windows-x64", "linux-x64"):
        raise ValueError("Unknown product or platform")


def verify(path: Path, record: dict) -> dict:
    """Check a locally pinned record without unpacking or running any product."""
    try:
        product, platform = record["product"], record["platform"]
        _matrix(product, platform)
        _reject_link(path)
        for key, value in _outer(path).items():
            if record[key] != value:
                raise ValueError(f"Archive mismatch: {key}")
        found = {}
        manifest = None
        for name, mode, stream, size in _members(path, platform):
            if name in found or mode not in {0o644, 0o755}:
                raise ValueError(f"Duplicate path or unexpected mode: {name}")
            if name == "manifest.json":
                raw = stream.read()
                digest = _digest(raw)
                if digest != record["manifest_digest"] or mode != 0o644:
                    raise ValueError("Manifest digest or mode mismatch")
                manifest = json.loads(raw)
            else:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            found[name] = (digest, size, mode)
        _names(found)
        if (not isinstance(manifest, dict) or manifest["manifest_version"] != 1 or
                manifest["product"] != product or manifest["platform"] != platform or
                manifest["build_id"] != record["build_id"]):
            raise ValueError("Manifest identity mismatch")
        del found["manifest.json"]
        entries = manifest["files"]
        mandatory = {"NOTICE.md", "notices/components.json", "notices/spdx.json",
                     "notices/provenance.json", "notices/nlohmann/LICENSE.MIT",
                     "notices/sources/nlohmann/json.hpp"}
        if manifest["lua"]:
            mandatory.update(("notices/lua/LICENSE.MIT", "notices/sources/lua/lua.h"))
        missing = mandatory - found.keys()
        if missing:
            raise ValueError(f"Missing notices: {sorted(missing)}")
        if not isinstance(entries, list) or len(entries) != len(found):
            raise ValueError("Member count mismatch")
        for component in (["nlohmann", "lua"] if manifest["lua"] else ["nlohmann"]):
            if found[f"notices/{component}/LICENSE.MIT"][0] != UPSTREAM[component][3]:
                raise ValueError(f"License mismatch: {component}")
        if found["notices/sources/nlohmann/json.hpp"][0] != UPSTREAM["nlohmann"][4]:
            raise ValueError("Source mismatch: nlohmann")
        if manifest["lua"]:
            source_lock = "".join(p.rsplit("/", 1)[1] + ":" + found[p][0]
                                  for p in sorted(found) if p.startswith("notices/sources/lua/"))
            if _digest(source_lock.encode()) != UPSTREAM["lua"][4]:
                raise ValueError("Source mismatch: lua")
        for row in entries:
            name = row["path"]
            if found.pop(name, None) != (row["sha256"], row["size"], row["mode"]):
                raise ValueError(f"Member mismatch: {name}")
        return manifest
    except (KeyError, TypeError, EOFError, OSError, tarfile.TarError, zipfile.BadZipFile, zlib.error) as exc:
        raise ValueError(f"Cannot verify {path}: {exc}") from exc


def pack(source: Path, output: Path, product: str, platform: str, metadata: dict) -> dict:
    """Pack an explicitly staged product. Never replace existing unrelated bytes."""
    _matrix(product, platform)
    if output.resolve().is_relative_to(source.resolve()):
        raise ValueError("Output must be outside the staged tree")
    files = _collect(source, product, metadata)
    payload = _inventory(files)
    args = {**metadata, "product": product, "platform": platform}
    args.setdefault("lua", product == "player" or
                    product == "editor" and ".runtime/game/build/b3d-game.exe" in files)
    build_id = args.get("build_id") or _digest(_json([args, payload]))
    args.update(build_id=build_id, external_distribution=False)
    attachments = _notices(product, platform, args, build_id, payload)
    files.update(attachments)
    tools = dict(python=sys.version.split()[0], zlib=zlib.ZLIB_RUNTIME_VERSION,
                 compression="zip-deflate-default" if platform == "windows-x64" else "gzip-6",
                 archive_script_sha256=_digest(Path(__file__).read_bytes()))
    provenance = {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": f["path"], "digest": {"sha256": f["sha256"]}} for f in payload],
        "predicateType": "https://slsa.dev/provenance/v1",
        "predicate": {"buildDefinition": {"buildType": "https://b3d.invalid/local/m20",
                                          "externalParameters": args, "internalParameters": tools,
                                          "resolvedDependencies": [
                                              {"name": f["path"], "digest": {"sha256": f["sha256"]}}
                                              for f in _inventory(attachments) if f["component"] in UPSTREAM]},
                      "runDetails": {"builder": {"id": "https://b3d.invalid/local/m20-archive"}}},
    }
    files["notices/provenance.json"] = (_json(provenance), 0o644, "release")
    rows = _inventory(files)
    if [row for row in rows if row["component"] == product] != payload:
        raise ValueError("Staged inputs changed while packaging")
    manifest = _json({**args, "build_id": build_id, "manifest_version": 1, "files": rows,
                      "external_distribution": False})
    files["manifest.json"] = (manifest, 0o644, "release")
    _names(files)
    rows.append({"path": "manifest.json", "mode": 0o644, "size": len(manifest)})
    rows.sort(key=lambda row: row["path"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent, prefix="m20-") as tmp:
        temp = Path(tmp) / "candidate"
        _write(temp, files, rows, platform)
        record = dict(**_outer(temp), product=product, platform=platform, build_id=build_id,
                      manifest_digest=_digest(manifest), external_distribution=False)
        verify(temp, record)
        try:
            os.link(temp, output)
        except FileExistsError:
            verify(output, record)
    return record


@contextmanager
def _open(data):
    with (data.open("rb") if isinstance(data, Path) else io.BytesIO(data)) as stream:
        yield stream


def _inventory(files):
    rows = []
    for name, (data, mode, component) in sorted(files.items()):
        with _open(data) as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        size = data.stat().st_size if isinstance(data, Path) else len(data)
        rows.append(dict(path=name, sha256=digest, size=size, mode=mode, component=component))
    return rows


def _upstream(component):
    folder, version, url, license_lock, source_lock = UPSTREAM[component]
    root = GAME / folder
    _reject_link(root)
    license_path = root / "LICENSE.MIT"
    _reject_link(license_path)
    license_text = license_path.read_bytes()
    if _digest(license_text) != license_lock:
        raise ValueError(f"License mismatch: {component}")
    paths = ([root / "json.hpp"] if component == "nlohmann" else
             sorted(p for p in root.iterdir() if p.suffix in {".c", ".h"}))
    for path in paths:
        _reject_link(path)
    sources = {path.name: path.read_bytes() for path in paths}
    lock = (_digest(sources["json.hpp"]) if component == "nlohmann" else
            _digest("".join(k + ":" + _digest(v) for k, v in sources.items()).encode()))
    if lock != source_lock:
        raise ValueError(f"Source mismatch: {component}")
    license_name = f"notices/{component}/LICENSE.MIT"
    files = {license_name: (license_text, 0o644, component)}
    for name, data in sources.items():
        files[f"notices/sources/{component}/{name}"] = (data, 0o644, component)
    return files, dict(name=component, version=version, license="MIT", license_file=license_name,
                       license_sha256=license_lock, source_digest=source_lock, upstream=url,
                       source_files=sorted(set(files) - {license_name}))


def _notices(product, platform, metadata, build_id, payload):
    files = {}
    components = []
    names = ["nlohmann"]
    if metadata["lua"]:
        names.append("lua")
    for name in names:
        attachments, info = _upstream(name)
        files.update(attachments)
        components.append(info)
    if product == "editor" and metadata.get("python_editor") and platform == "windows-x64":
        installed = {row["path"]: row["sha256"] for row in payload}
        bundled = {"CPython": "python/LICENSE.txt", "Tk": "python/tcl/tk8.6/license.terms"}
        for name, path in bundled.items():
            if name == "Tk" and not any(f.startswith("python/tcl/tk") for f in installed):
                continue
            if name == "CPython" and "python/python.exe" not in installed:
                continue
            if path not in installed:
                raise ValueError(f"Missing bundled license: {path}")
            components.append(dict(name=name, version="NOASSERTION", license="NOASSERTION",
                                   upstream="NOASSERTION", license_file=path,
                                   license_sha256=installed[path], source_files=[]))
    pending = [row["path"] for row in payload]
    records = {"components": components, "rights_pending": pending,
               "asset_sources": metadata.get("asset_sources", []),
               "external_distribution": False}
    title = f"B3D {product} / {platform}"
    notice = [f"# {title}", "", "僅供本地驗證。自有程式、素材及執行期相依項的散布條件待權利人確認。",
              "見 notices/components.json 的逐檔清單以及 notices/spdx.json。", ""]
    packages = [dict(name=title, SPDXID="SPDXRef-B3D", versionInfo=build_id,
                     downloadLocation="NOASSERTION", licenseDeclared="NOASSERTION",
                     licenseConcluded="NOASSERTION", copyrightText="NOASSERTION", filesAnalyzed=False)]
    relationships = []
    for info in components:
        ident = "SPDXRef-" + info["name"]
        packages.append(dict(name=info["name"], SPDXID=ident, versionInfo=info["version"],
                             downloadLocation=info["upstream"], licenseDeclared=info["license"],
                             licenseConcluded=info["license"], copyrightText="NOASSERTION",
                             filesAnalyzed=False))
        relationships.append(dict(spdxElementId="SPDXRef-B3D", relationshipType="CONTAINS",
                                  relatedSpdxElement=ident))
        notice.append(f"- {info['name']} {info['version']} · {info['license']} · {info['license_file']}")
    spdx = {"spdxVersion": "SPDX-2.3", "dataLicense": "CC0-1.0", "SPDXID": "SPDXRef-DOCUMENT",
            "name": title, "documentNamespace": "https://b3d.invalid/spdx/" + _digest(_json(packages)),
            "creationInfo": {"creators": ["Tool: B3D-m20-archive"], "created": STAMPTIME,
                             "comment": "Fixed build epoch for reproducible unsigned candidates"},
            "documentDescribes": ["SPDXRef-B3D"], "packages": packages, "relationships": relationships}
    files["NOTICE.md"] = (("\n".join(notice) + "\n").encode(), 0o644, "release")
    files["notices/components.json"] = (_json(records), 0o644, "release")
    files["notices/spdx.json"] = (_json(spdx), 0o644, "release")
    return files
