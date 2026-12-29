"""從乾淨檢出建立一個平台的四種本機預覽，或合併兩平台的驗證輸入。"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import runpy
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

import m20_native_support as support
from m20_native_support import check, digest, read, save, tree

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / ".runtime/m20"
WIN = os.name == "nt"
SYSTEM = "windows" if WIN else "linux"
PLATFORM = SYSTEM + "-x64"
EXT = support.suffix(SYSTEM)
PRODUCTS = {"player", "server", "sdk", "editor"}
EXTRAS = ("docs/game/M20_SDK.md", "docs/game/MODULES.md", *support.RESEARCH_INPUTS)


def tool(script, *args):
    print(script, *args, flush=True)
    subprocess.run([sys.executable, "-B", "-X", "utf8", ROOT/"scripts"/(script+".py"),
                    *map(str, args)], cwd=ROOT, check=True)


def doctor(prefix):
    check(sys.version_info >= (3, 11) and not sys.flags.optimize, "Use Python 3.11+ without -O")
    check(sys.platform in ("win32", "linux") and platform.machine().lower() in ("amd64", "x86_64"),
          "Build on a native Windows or Linux x64 system")
    tools = ["cmake", "ninja"]
    tools += ["cl", "dumpbin", "rc", "powershell.exe"] if WIN else ["clang++", "pkg-config", "readelf"]
    paths = {name: shutil.which(name) for name in tools}
    check(all(paths.values()), ("missing tools", [k for k, v in paths.items() if not v]))
    version = subprocess.check_output(["cmake", "--version"], text=True).split()[2]
    check(tuple(map(int, version.split(".")[:2])) >= (3, 25), "CMake 3.25+ required")
    import tkinter
    check(hasattr(tarfile, "data_filter"), "Update Python for tarfile.data_filter")
    if WIN:
        check(os.environ.get("VULKAN_SDK"), "Set VULKAN_SDK before building")
        sdk = Path(os.environ["VULKAN_SDK"]) / "Bin"
        for name, sha in runpy.run_path(str(ROOT/"game/render/shaders/build.py"))["TOOLS"].items():
            check(digest(sdk/name).upper() == sha, ("Vulkan shader tool mismatch", name))
        for name in ("Lib", "DLLs", "tcl/tk8.6/license.terms", "python.exe", "pythonw.exe", "LICENSE.txt"):
            check((Path(sys.base_prefix)/name).exists(), ("incomplete CPython installation", name))
    else:
        subprocess.run(["python3", "-I", "-B", "-c", "import tkinter"], check=True)
        for names in (("glslangValidator", "glslang"), ("spirv-val",)):
            check(any(shutil.which(name) or (prefix/"bin"/name).is_file() for name in names), names)
        subprocess.run(["pkg-config", "--exists", "gdk-pixbuf-2.0", "openssl >= 3"], check=True)
    return dict(platform=PLATFORM, tools=paths, python=sys.version, tk=tkinter.TkVersion, cmake=version)


def inputs():
    return {p.relative_to(ROOT).as_posix(): digest(p)
            for p in sorted([ROOT/n for n in EXTRAS] +
                            [p for n in ("game", "b3d") for p in (ROOT/n).rglob("*")
                             if p.is_file() and "__pycache__" not in p.parts])}


def pack(output, folders):
    flags = [item for platform_id, folder in folders.items()
             for item in ("--"+platform_id, folder)]
    if WIN:
        # SQLite uses a file: URI and cannot open a Win32 extended-length
        # authority. Keep the disposable, deeply nested workspace short.
        check(not output.exists(), "Choose a fresh release directory")
        with TemporaryDirectory(prefix="b") as tmp:
            built = Path(tmp)/"p"
            tool("m20_candidate", built, *flags)
            shutil.copytree(built, output, ignore=shutil.ignore_patterns("workspace"))
    else:
        tool("m20_candidate", output, *flags)
    index = read(output/"packages/index.json")
    matrix = {(p["platform"], p["product"]) for p in index["packages"]}
    check(matrix == {(p, k) for p in folders for k in PRODUCTS}
          and len(matrix) == len(index["packages"]) and index["external_distribution"] is False,
          "unexpected package set")
    return index["release_id"]


def stage(root):
    evidence = support.verify_build(root, SYSTEM)
    native, server, dest = root/SYSTEM, root/(SYSTEM+"-server"), root/"stage"
    dest.mkdir()
    report = read(root/(SYSTEM+"-network.json"))
    for role in ("server", "client"):
        name = "b3d-"+role+EXT
        check(report[role+"_sha256"] == digest(server/name), "network inputs changed")
        shutil.copy2(server/name, dest/name)
    check(report["handshake"] == read(server/"handshake.json"), "wrong handshake")
    shutil.copy2(server/"handshake.json", dest)
    shutil.copytree(root/"support"/SYSTEM/"sdk-dist", dest/"sdk-dist")
    shutil.copy2(root/(SYSTEM+"-install")/("b3d-install"+EXT), dest)
    for name in ("b3d-island"+EXT, "CMakeCache.txt", "b3d-modules.txt", "b3d-player-backends.txt"):
        shutil.copy2(native/name, dest)
    if (native/"b3d-save-format.txt").exists():
        shutil.copy2(native/"b3d-save-format.txt", dest)
    shutil.copytree(native/"shaders", dest/"shaders", ignore=shutil.ignore_patterns("*.d", "*.pdb"))
    tool("package_m18", "--build", native, "--runtime", native/("b3d-game"+EXT),
         "--output", dest/"editor-dist")
    check(evidence == support.verify_build(root, SYSTEM), "native files changed during staging")
    return dest


def build(args):
    env = doctor(args.sdl_prefix)
    name = "bootstrap" + args.name
    root = BASE/(name+"-build")
    check(not (BASE/name).exists() and not (BASE/(name+"-input")).exists(), "Choose a new name")
    root.mkdir(parents=True, exist_ok=False)
    save(root/"tools.json", env)
    snapshot = inputs()
    for item in snapshot:
        target = root/"source"/item
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/item, target)
    check(snapshot == tree(root/"source"), "source changed during capture")
    save(root/"snapshot.json", snapshot)
    for task in ("support", "editor", "server", "network"):
        tool("m20_tide", task, "--profile", "breakwater", "--name", name,
             "--jobs", args.jobs, "--sdl-prefix", args.sdl_prefix)
    dest = stage(root)
    finish(root, dest, snapshot)


def finish(root, dest, snapshot):
    before = tree(dest)
    output = root/"release"
    rid = pack(output, {PLATFORM: dest})
    verify_release(root, dest, snapshot, before, output, rid)


def verify_release(root, dest, snapshot, before, output, rid):
    with TemporaryDirectory(prefix="b") as tmp:
        evidence, sdk = Path(tmp)/"e", Path(tmp)/"s"
        try:
            tool("m20_probe", output, "--evidence", evidence)
            tool("m20_sdk", output/"packages/index.json", sdk, "--release-id", rid)
        finally:
            for src, target in ((evidence, output/"evidence"/PLATFORM), (sdk, output/"sdk")):
                if src.is_dir():
                    target.mkdir(parents=True, exist_ok=False)
                    for path in src.iterdir():
                        if path.is_file() and path.suffix in (".json", ".log"):
                            shutil.copy2(path, target)
    check(read(output/"sdk/report.json")["passed"], "SDK probe failed")
    check(before == tree(dest) and snapshot == inputs() == tree(root/"source"), "input drift")
    save(root/"ready.json", dict(platform=PLATFORM, release_id=rid, stage=before,
                                 snapshot_sha256=digest(root/"snapshot.json")))
    print(json.dumps(dict(release_id=rid, packages=str(output/"packages"))))


def combine(args):
    sources = inputs()
    folders = {}
    locks = {}
    for system in support.SYSTEMS:
        root = getattr(args, system).resolve(strict=True)
        ready = read(root/"ready.json")
        key = system+"-x64"
        check(ready["platform"] == key and ready["snapshot_sha256"] == digest(root/"snapshot.json")
              and sources == read(root/"snapshot.json"), ("source or platform mismatch", system))
        folders[key] = root/"stage"
        locks[key] = ready["stage"]
        check(tree(folders[key]) == locks[key], ("input mismatch", system))
    output = BASE/("bootstrap"+args.name+"-combined")
    rid = pack(output, folders)
    check(sources == inputs() and all(tree(d) == locks[k] for k, d in folders.items()), "input drift")
    print(json.dumps(dict(release_id=rid, packages=str(output/"packages"))))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("check", "build", "combine"):
        p = sub.add_parser(action)
        if action != "check":
            p.add_argument("--name", required=True, help="New ASCII alphanumeric build name")
        if action == "combine":
            for system in support.SYSTEMS:
                p.add_argument("--"+system, type=Path, required=True)
        else:
            p.add_argument("--sdl-prefix", default=Path("/usr"), type=Path)
        if action == "build":
            p.add_argument("--jobs", type=int, choices=range(1, 9), default=2)
    args = parser.parse_args()
    if not re.fullmatch("[A-Za-z0-9]{1,32}", getattr(args, "name", "check")):
        parser.error("Choose a fresh name with 1-32 ASCII letters or numbers")
    if args.action == "check":
        print(json.dumps(doctor(args.sdl_prefix), indent=2))
    elif args.action == "build":
        build(args)
    else:
        combine(args)


if __name__ == "__main__":
    main()
