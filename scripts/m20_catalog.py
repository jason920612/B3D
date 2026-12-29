"""Read installed M20 CLI contracts without opening a project, game window or server."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from b3d import B3DError, m20_archive as archive, m20_evidence
from scripts import m20_independent as field
from scripts.m20_readiness import require, pin_file

PRODUCT = {"player": "player", "client": "player", "server": "server", "sdk": "sdk",
           "editor": "editor", "authoring": "editor"}
WINDOWS = sys.platform == "win32"
PLATFORM = "windows-x64" if WINDOWS else "linux-x64"
EXT = ".exe" if WINDOWS else ""


def verify_product(folder, index, product):
    """The manifest binds the whole import tree, including the hidden editor runtime."""
    row = field.package(index, product, PLATFORM)
    archive._reject_link(folder)
    manifest = folder / "manifest.json"
    archive._reject_link(manifest)
    require(manifest.is_file(), "missing_manifest")
    _, data = pin_file(manifest, row["manifest_digest"])
    require(data["manifest_version"] == 1 and data["platform"] == PLATFORM
            and data["product"] == product and data["build_id"] == row["build_id"]
            and data["plan_id"] == index["plan_id"] and data["external_distribution"] is False
            and row["external_distribution"] is False, "manifest_identity")
    archive._names(["manifest.json", *(f["path"] for f in data["files"])])
    expected = {f["path"]: f for f in data["files"]}
    directories = {p.as_posix() for name in expected for p in Path(name).parents}
    seen = set()

    def visit(directory):
        for path in directory.iterdir():
            archive._reject_link(path)
            name = path.relative_to(folder).as_posix()
            info = path.stat()
            if stat.S_ISDIR(info.st_mode):
                require(name in directories, "unexpected_directory " + name)
                visit(path)
            elif name != "manifest.json":
                require(name in expected and stat.S_ISREG(info.st_mode), "unexpected_file " + name)
                entry = expected[name]
                with path.open("rb") as stream:
                    require(info.st_size == entry["size"] and
                            hashlib.file_digest(stream, "sha256").hexdigest() == entry["sha256"],
                            "file_mismatch " + name)
                seen.add(name)

    visit(folder)
    require(seen == expected.keys(), "incomplete_product " + product)
    return dict(build_id=row["build_id"], manifest_sha256=row["manifest_digest"],
                checked_files=len(seen) + 1), seen


def commands(role, operation):
    if role == "authoring":
        python = "./python/python.exe" if WINDOWS else "python3"
        prefix = [python, "-B", "-E", "-s", "-X", "utf8", "-m", "b3d"]
        if operation:
            return {"schema": [*prefix, "schema", operation, "--json"]}
        return {"capabilities": [*prefix, "capabilities", "--json"]}
    exe = "./b3d-" + role + EXT
    flag = "--" if role in ("player", "client", "server") else ""
    calls = {key: [exe, flag + key] for key in ("capabilities", "schema")}
    if role == "player":
        calls["worlds"] = [exe, "--list-worlds", "--json"]
    return calls


def discover(folder, argv):
    # Windows resolves relative executables against the parent process even with cwd.
    exe = str(folder / argv[0]) if argv[0].startswith("./") else argv[0]
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "TEMP", "TMP", "LANG") if k in os.environ}
    # Override Blender auto-discovery with a directory, never an executable.
    env.update(B3D_BLENDER=".", PATH=os.defpath if not WINDOWS else str(Path(env["SystemRoot"]) / "System32"))
    child = subprocess.run([exe, *argv[1:]], cwd=folder, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    require(child.returncode == 0, f"query_failed {folder.name} {argv[0]} {child.returncode}")
    response = m20_evidence._parse(child.stdout, "query")
    require(response.get("success") is not False and response.get("ok") is not False, "query_error")
    return dict(cwd=folder.name, argv=argv, response=response)


def compact_roles(results):
    """Preserve discovery commands and separate advertised names from reported availability."""
    compact = {}
    for role, calls in results.items():
        data = calls["capabilities"]["response"]
        if role == "player":
            names = dict(flags=data["flags"], worlds=sorted(calls["worlds"]["response"]["worlds"]))
        elif role == "sdk":
            names = dict(commands=data["commands"])
        elif role == "editor":
            names = dict(registered=sorted(x["operation"] for x in data["items"]))
        elif role == "authoring":
            operations = data["result"]["operations"]
            names = dict(reported_available=sorted(x["operation"] for x in operations if x["available"]),
                         reported_unavailable=sorted(x["operation"] for x in operations if not x["available"]))
        else:
            names = dict(registered=sorted(data["operations"]))
        compact[role] = dict(cwd=PRODUCT[role], argv={k: v["argv"] for k, v in calls.items()}, **names)
    return compact


def catalog(root, index_path, pin, roles=None, operation=None, compact=False):
    require(sys.platform in ("win32", "linux"), "unsupported_platform")
    if operation is not None:
        require(not compact, "schema_requires_full_output")
        require(re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)*", operation), "invalid_operation")
        require(not roles or set(roles) == {"authoring"}, "operation_requires_authoring")
        roles = ["authoring"]
    selected = dict.fromkeys(roles or PRODUCT)
    root = root.absolute()
    archive._reject_link(root)
    archive._reject_link(index_path)
    require(index_path.is_file(), "index_not_file")
    index = field.read_index(index_path, pin)
    products, files, queries = {}, {}, {}
    # Do not launch even the first role until every requested product is checked.
    for role in selected:
        product = PRODUCT[role]
        if product not in products:
            products[product], files[product] = verify_product(root / product, index, product)
        if product == "editor":
            required = {"b3d/__init__.py", "b3d/__main__.py", "game/editor/launcher.py"}
            if WINDOWS:
                required.add("python/python.exe")
            require(required <= files[product], "incomplete_editor")
        queries[role] = commands(role, operation)
        for argv in queries[role].values():
            if argv[0].startswith("./"):
                require(argv[0][2:] in files[product], "missing_executable " + role)
    results = {}
    for role, calls in queries.items():
        folder = root / PRODUCT[role]
        results[role] = {key: discover(folder, argv) for key, argv in calls.items()}
    return dict(schema="b3d.cli-catalog.1", platform=PLATFORM, release_id=index["release_id"],
                index_sha256=pin.lower(), products=products, compact=compact,
                roles=compact_roles(results) if compact else results,
                environment={"B3D_BLENDER": "."}, scope="discovery_only", operations_exercised=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, required=True, help="Parent of unpacked product directories")
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--index-sha256", required=True, help="Independently trusted digest of index.json")
    parser.add_argument("--role", action="append", choices=PRODUCT, help="Repeat to query a subset")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--operation", help="Query only the authoring schema for one operation")
    group.add_argument("--compact", action="store_true", help="Keep discovery commands and names only")
    args = parser.parse_args()
    try:
        report = catalog(args.root, args.index, args.index_sha256, args.role, args.operation, args.compact)
        print(json.dumps(dict(success=True, result=report), allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired,
            B3DError, m20_evidence.Issue) as exc:
        print(json.dumps(dict(success=False, error=str(exc))))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
