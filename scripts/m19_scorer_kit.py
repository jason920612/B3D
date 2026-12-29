"""重建或核對獨立 M19 研究來源。核對、解壓不需要 Git，也不執行 ZIP 內的程式。"""
import argparse
import io
import json
from pathlib import Path
import subprocess
import sys
from zipfile import BadZipFile, ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from m19_authoring import EXTENSIONS, archive, digest, pinned, require, validate


ROOT = Path(__file__).resolve().parents[1]
ENGINE = "1e541aaebf3746d8b2b5b1941a7913286ea2cf1c"
REVISION = "7936eab0e26d5e088d0407433c7e4adfb810f38a"
MODULES = ["npc_clearance"]
SOURCE_PIN = "2d63ca79a65a514788620589d8a392e5c73b008cbfbe105314e04f6879612ff9"
INPUTS_PIN = "8f3e3bc03a0a795fefdd863d679f120c0adcf3c3fd753b7fceef2692c7039f9d"
NATIVE = {"game/CMakeLists.txt", "game/modules.cmake", "scripts/build_game.ps1", "scripts/build_m6.ps1",
          "game/play/npc_intent.hpp", "game/play/npc_motion.hpp"}
ROOTS = {"src", "vendor", "plugins", "cmake", "linux", "physics", "npc"}
EXAMPLES = {"examples/scorer/" + name for name in ("clearance.cpp", "study.py", "README.md")}
GUIDE = """# NPC 避障研究套件

從這個目錄開啟終端。Windows 用 python，Linux 用 python3。需要 Python 3.11 以上。

```text
python -B -E -s -X utf8 -m b3d schema game.research.source --json
python -B -E -s -X utf8 -m b3d schema game.research.build --json
```

請參考 [可修改的評分器與分段研究指令](examples/scorer/README.md)。
原生來源位於 game/，候選示例位於 examples/scorer/，兩者彼此獨立。
使用 modules=["npc_clearance"]，勿直接覆寫基準檔案。

原生編譯另需 C++23、CMake 3.25 以上與 Ninja。
Windows x64 使用 Visual Studio 2022、Windows SDK 及 PowerShell。
Linux x64 使用 Clang、OpenSSL 3 開發套件及 glibc。
請在自己控制的私人目錄中操作。套件不含執行授權或沙箱。
核對來源和補丁後，只為信任的候選設定 B3D_RESEARCH_TRUSTED_DIGEST。
原生程式繼承操作者權限。本套件不切換發行通道，僅供本機研究。
""".encode("utf-8")


def native(path):
    parts = path.split("/")
    return path in NATIVE or (
        len(parts) >= 3 and parts[0] == "game" and parts[1] in ROOTS
        and (parts[-1] == "CMakeLists.txt" or Path(path).suffix in EXTENSIONS))


def git(*args, data=None):
    return subprocess.run(["git", "--no-replace-objects", *args], cwd=ROOT, input=data,
                          check=True, stdout=subprocess.PIPE).stdout


def snapshot(revision, paths, accept):
    # Obtain the committed blobs without checkout filters or CRLF translation.
    objects = {}
    seen = set()
    for item in git("ls-tree", "-rz", revision, "--", *paths).split(b"\0"):
        if not item:
            continue
        detail, name = item.split(b"\t", 1)
        key = name.decode()
        if not accept(key):
            continue
        validate(key, seen)
        mode, kind, oid = detail.split()
        require(mode in (b"100644", b"100755") and kind == b"blob", "INVALID_SOURCE " + key)
        objects[key] = oid
    stream = io.BytesIO(git("cat-file", "--batch", data=b"\n".join(objects.values()) + b"\n"))
    result = {}
    for name, expected in objects.items():
        oid, kind, size = stream.readline().split()
        require(oid == expected and kind == b"blob", "WRONG_BLOB " + name)
        result[name] = stream.read(int(size))
        require(stream.read(1) == b"\n", "TRUNCATED_BLOB " + name)
    return result


def inputs():
    files = snapshot(ENGINE, ["game", "scripts"], native)
    files.update(snapshot(REVISION, ["b3d", "examples/scorer"],
                          lambda n: (n.startswith("b3d/") and n.endswith(".py")) or n in EXAMPLES))
    files["README.md"] = GUIDE
    return files


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def manifest(files):
    hashes = {k: digest(v) for k, v in files.items()}
    sources = {k: v for k, v in hashes.items() if native(k)}
    require(digest(encode(dict(modules=MODULES, files=sources))) == SOURCE_PIN, "NATIVE_SOURCE_MISMATCH")
    require(digest(encode(hashes)) == INPUTS_PIN, "KIT_INPUTS_MISMATCH")
    return dict(schema="b3d.m19.scorer-kit.1", engine_revision=ENGINE, cli_revision=REVISION,
                files=hashes, native_files=sources, modules=MODULES, source_digest=SOURCE_PIN,
                external_distribution=False)


def bundle(files):
    entries = {**files, "source.json": encode(manifest(files))}
    output = io.BytesIO()
    with ZipFile(output, "w") as z:
        for name, body in sorted(entries.items()):
            info = ZipInfo(name)
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, body)
    return output.getvalue()


def inspect(raw):
    files = archive(raw)
    header = files.pop("source.json", None)
    require(header == encode(manifest(files)), "BAD_MANIFEST")
    require(raw == bundle(files), "NONCANONICAL_ARCHIVE")
    files["source.json"] = header
    return files


def unpack(files, dest):
    dest = dest.absolute()
    require(dest.parent.is_dir() and dest.parent.resolve() == dest.parent, "DESTINATION_PARENT_REQUIRED")
    dest.mkdir(mode=0o700, exist_ok=False)
    for key, body in files.items():
        path = dest / key
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    for verb in ("build", "verify", "extract"):
        sub = commands.add_parser(verb, allow_abbrev=False)
        sub.add_argument("--archive", type=Path, required=True)
        if verb != "build":
            sub.add_argument("--sha256", required=True, help="Externally trusted SHA-256")
        if verb == "extract":
            sub.add_argument("--destination", type=Path, required=True)
    args = parser.parse_args()
    try:
        raw = bundle(inputs()) if args.action == "build" else pinned(args.archive, args.sha256)
        files = inspect(raw)
        if args.action == "build":
            with args.archive.open("xb") as out:
                out.write(raw)
        if args.action == "extract":
            unpack(files, args.destination)
        print(json.dumps(dict(success=True, action=args.action, sha256=digest(raw), size=len(raw),
                              members=len(files), source_digest=SOURCE_PIN, external_distribution=False)))
    except (ValueError, OSError, BadZipFile, subprocess.CalledProcessError) as exc:
        print(json.dumps(dict(success=False, error=str(exc))))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
