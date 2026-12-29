"""Build or compare the pinned, offline Inlet CLI catalog. Does not launch any product."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
from zipfile import ZipFile, ZipInfo

PROJECT = Path(__file__).resolve().parents[1]
SOURCE = "33d27879662b2ccf22e2a02637d06da8243c7574"
INDEX_SHA256 = "4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60"
DEFAULT_INDEX = PROJECT / "dist/B3D-M20-preview-c2404663/index.json"
DEFAULT_DEST = PROJECT / "dist/B3D-Inlet-c2404663/catalog.pyz"

# Fixed import closure for m20_catalog and the original index verifier at SOURCE.
# No working-tree Python modules, cached bytecode or native tools are packaged.
B3D = """
__init__ cli creative_commands_api creative_commands_mesh creative_commands_motion
creative_commands_render creative_commands_road discovery engine_install_commands forge_commands
game game_commands game_commands_m10 game_commands_m11 game_commands_m11_bake game_commands_m12
game_commands_m13 game_commands_m14 game_commands_m15 game_commands_m16 game_commands_m17
game_commands_m18 game_commands_m18_sync game_commands_m19 game_commands_m19_player
game_commands_m19_source game_commands_m20 game_commands_m7 game_commands_m8 game_commands_m9
m10_audio m10_graph m19player m19state m20 m20_archive m20_evidence m3cli m5cli_commands
migration_commands sim_commands store studio_commands tool_commands
""".split()
SCRIPTS = ["m20_catalog", "m20_independent", "m20_readiness"]

ENTRY = '''"""Query unpacked Inlet products using the built-in release index."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

if sys.version_info < (3, 11):
    sys.exit("Python 3.11+ required")
from scripts.m20_catalog import PRODUCT, catalog, B3DError, m20_evidence

kit = Path(sys.argv[0]).resolve(strict=True)
parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
parser.add_argument("--root", type=Path, default=kit.parent, help="Product parent, default next to this kit")
parser.add_argument("--role", action="append", choices=PRODUCT, help="Repeat to select more roles")
group = parser.add_mutually_exclusive_group()
group.add_argument("--operation", help="Query only one authoring schema")
group.add_argument("--compact", action="store_true", help="Keep discovery commands and names only")
args = parser.parse_args()
try:
    with TemporaryDirectory(prefix="b3d-index-") as tmp:
        index = Path(tmp) / "index.json"
        with ZipFile(kit) as source:
            index.write_bytes(source.read("index.json"))
        result = catalog(args.root, index, "__PIN__", args.role, args.operation, args.compact)
    print(json.dumps(dict(success=True, result=result), allow_nan=False))
except (OSError, ValueError, KeyError, TypeError, BadZipFile, subprocess.TimeoutExpired,
        B3DError, m20_evidence.Issue) as exc:
    print(json.dumps(dict(success=False, error=str(exc))))
    sys.exit(1)
'''


def sources():
    names = [f"b3d/{name}.py" for name in B3D] + [f"scripts/{name}.py" for name in SCRIPTS]
    request = "".join(f"{SOURCE}:{name}\n" for name in names).encode()
    response = subprocess.run(["git", "--no-replace-objects", "cat-file", "--batch"], cwd=PROJECT,
                              input=request, stdout=subprocess.PIPE, check=True)
    data = BytesIO(response.stdout)
    for name in names:
        header = data.readline().split()
        if len(header) != 3 or header[1] != b"blob":
            raise ValueError(f"missing source {SOURCE}:{name}")
        content = data.read(int(header[2]))
        if data.read(1) != b"\n":
            raise ValueError(f"truncated source {name}")
        yield name, content


def build(index):
    raw = index.read_bytes()
    if sha256(raw).hexdigest() != INDEX_SHA256:
        raise ValueError("index_digest")
    members = dict(sources())
    members["scripts/__init__.py"] = b""
    members["__main__.py"] = ENTRY.replace("__PIN__", INDEX_SHA256).encode("utf-8")
    members["index.json"] = raw
    output = BytesIO()
    # Stored entries avoid compressor-version drift across Python distributions.
    with ZipFile(output, "w") as bundle:
        for name, contents in sorted(members.items()):
            entry = ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            bundle.writestr(entry, contents)
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--destination", type=Path, default=DEFAULT_DEST, help="New .pyz or existing with --verify")
    parser.add_argument("--verify", action="store_true", help="Reconstruct and compare without writing")
    args = parser.parse_args()
    try:
        expected = build(args.index)
        if args.verify:
            with args.destination.open("rb") as stream:
                if stream.read(len(expected) + 1) != expected:
                    raise ValueError("catalog_kit_mismatch")
        else:
            with args.destination.open("xb") as stream:
                stream.write(expected)
        print(json.dumps(dict(success=True, action="verify" if args.verify else "build", source=SOURCE,
                              index_sha256=INDEX_SHA256, sha256=sha256(expected).hexdigest(), size=len(expected))))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(json.dumps(dict(success=False, error=str(exc))))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
