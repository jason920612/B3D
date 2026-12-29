"""Build the Jetty editor preview from the pinned Git revision in a fresh directory."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == "win32"
if WINDOWS:
    REVISION = "1d2f1b26214159e152ec9ca6b48e1175eb7cff01"
    SOURCE_SHA256 = "f1ce7585ec81a9ac5e11c9542197562aa682d2e7d7659086078e4715565ab55d"
else:
    REVISION = "7d9f1571be5a994f01aa9f7ded612982955ecdb8"
    SOURCE_SHA256 = "9805d1883ae9436d0be50ad27af31074f06b5b5f9dc8acb1bc0f167e08f57c56"
INPUTS = ("game", "b3d", "scripts/package_m18.py", "scripts/build_m10_island.py",
          "tests/test_m10_graph.cpp", "examples/start/island.json", "examples/start/lighthouse.json",
          "examples/city/world.json", "examples/city/lock.json", "examples/tools/road/workflow.json",
          "examples/tools/road/manifest.json")
PLATFORM = "windows-x64" if WINDOWS else "linux-x64"
EXT = ".exe" if WINDOWS else ""
LIB = "b3d_npc_clearance.lib" if WINDOWS else "libb3d_npc_clearance.a"
MODULES = "assets,physics,play,npc,lighting,trial,animation,effects,advanced,network,world"
TARGETS = ["b3d-game", "b3d-island", "b3d_counter_v1", "b3d_counter_v2"]
OPTIONS = dict(CMAKE_BUILD_TYPE="Release", BUILD_TESTING="OFF", B3D_MODULES="ON",
               B3D_MODULE_LIST="all" if WINDOWS else MODULES, B3D_NPC_CLEARANCE="ON")
if WINDOWS:
    TARGETS.append("b3d-editor")
    OPTIONS.update(B3D_PORTABLE_RELEASE="ON", B3D_RENDER="ON", B3D_ADVANCED_DXR="ON")
else:
    OPTIONS.update(B3D_PLAYER_VULKAN="ON")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def capture(src):
    raw = subprocess.check_output(["git", "--no-replace-objects", "-c", "core.autocrlf=false",
                                   "archive", "--format=tar", REVISION, "--", *INPUTS], cwd=ROOT)
    src.mkdir()
    with tarfile.open(fileobj=BytesIO(raw)) as archive:
        for item in archive:
            if item.isdir():
                continue
            path = src / item.name
            require(item.isfile() and path.resolve().is_relative_to(src), "Unexpected archive member")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as output:
                output.write(archive.extractfile(item).read())


def snapshot(src):
    files = sorted(p for name in INPUTS for p in
                   ((src / name).rglob("*") if name in ("game", "b3d") else [src / name])
                   if not p.is_dir())
    hashes = {p.relative_to(src).as_posix(): digest(p) for p in files}
    pin = sha256(json.dumps(hashes, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    require(pin == SOURCE_SHA256, f"Unexpected source digest {pin}")
    return dict(revision=REVISION, source_sha256=pin, inputs=len(hashes), platform=PLATFORM,
                external_distribution=False)


def check_config(src, build):
    cache = {}
    for line in (build / "CMakeCache.txt").read_text().splitlines():
        if "=" in line and not line.startswith(("#", "//")):
            name, value = line.split("=", 1)
            cache[name.split(":")[0]] = value
    require(all(cache.get(k) == v for k, v in OPTIONS.items()), "Unexpected CMake options")
    require(Path(cache["CMAKE_HOME_DIRECTORY"]).samefile(src / ("game" if WINDOWS else "game/linux")),
            "Unexpected CMake source directory")
    modules = (build / "b3d-modules.txt").read_text().splitlines()
    expected = MODULES.split(",") + (["editor", "release"] if WINDOWS else [])
    require(modules == sorted(expected), "Unexpected module list")
    if WINDOWS:
        require("B3D_SHADER_PYTHON" not in (build / "compile_commands.json").read_text(),
                "Build-host Python embedded in portable target flags")
    return modules


def check_editor(src, build, editor):
    lock = (build / "generated/npc_clearance.hpp").read_text()
    policy = digest(build / LIB)
    header = digest(src / "game/npc/steer_policy.h")
    impl = digest(src / "game/npc/clearance/clearance.cpp")
    version = sha256(f"clearance.v1:{header}:{impl}:{PLATFORM}".encode()).hexdigest()
    for macro, value in (("BINARY", policy), ("DIGEST", version)):
        require(f'#define B3D_CLEARANCE_{macro} "{value}"' in lock, "Unexpected steering lock")
    native = editor / ".runtime/game/build"
    host = (native / "b3d-game.exe").read_bytes()
    require(host == (build / ("b3d-game" + EXT)).read_bytes() and
            all(v.encode() in host for v in (policy, version)), "Unexpected editor host")
    island = "b3d-island" + EXT
    require(digest(native / island) == digest(build / island), "Unexpected playtest binary")
    launcher = editor / ("b3d-editor" + EXT)
    if WINDOWS:
        require(digest(launcher) == digest(build / launcher.name), "Unexpected editor launcher")
        require((editor / "python/python.exe").is_file() and
                digest(native / "shaders/build.py") == digest(src / "game/render/shaders/build.py"),
                "Missing portable shader tools")
    else:
        require(launcher.read_bytes() ==
                b'#!/bin/sh\nexec python3 -I -B "$(dirname "$0")/game/editor/launcher.py" "$@"\n'
                and os.access(launcher, os.X_OK), "Unexpected editor launcher")
    for folder in ("b3d", "game/editor"):
        for path in (src / folder).rglob("*"):
            if path.suffix in (".py", ".gltf"):
                require(digest(editor / path.relative_to(src)) == digest(path), f"Different {path.name}")
    return dict(host_sha256=sha256(host).hexdigest(), playtest_sha256=digest(native / island),
                launcher_sha256=digest(launcher), policy_sha256=policy,
                policy_id=version)


def execute(args):
    require(WINDOWS or sys.platform == "linux", "Windows or Linux x64 required")
    if args.command == "build":
        require(args.jobs > 0, "Expected positive --jobs")
    if args.command == "verify":
        src, build, editor = args.source.resolve(), args.build.resolve(), args.editor.resolve()
    else:
        root = args.output.absolute()
        root.mkdir(mode=0o700, parents=True, exist_ok=False)
        src, build, editor = [root.resolve() / sub for sub in ("source", "build", "editor")]
        capture(src)
    result = snapshot(src)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")

    def run(*argv):
        subprocess.run(argv, cwd=src, env=env, stdout=sys.stderr, check=True)

    if args.command != "verify":
        compiler = shutil.which("cl.exe") if WINDOWS else "clang++"
        require(compiler, "Run scripts/build_m6.ps1 -EnvironmentOnly first")
        options = dict(OPTIONS)
        if not WINDOWS:
            options["B3D_SDL_PREFIX"] = args.sdl_prefix.resolve()
        run("cmake", "-S", src / ("game" if WINDOWS else "game/linux"), "-B", build,
            "-G", "Ninja", f"-DCMAKE_CXX_COMPILER={compiler}",
            *(f"-D{k}={v}" for k, v in options.items()))
    result.update(modules=check_config(src, build), action=args.command)
    if args.command == "build":
        run("cmake", "--build", build, "--parallel", str(args.jobs), "--target", *TARGETS)
        run(sys.executable, "-I", "-B", src / "scripts/package_m18.py", "--build", build,
            "--runtime", build / ("b3d-game" + EXT), "--output", editor)
    if args.command != "configure":
        result.update(check_editor(src, build, editor))
    snapshot(src)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("configure", "build"):
        sub = commands.add_parser(name, help="Use a new directory, never a previous build")
        sub.add_argument("--output", required=True, type=Path)
        if not WINDOWS:
            sub.add_argument("--sdl-prefix", type=Path, default=Path("/usr"))
        if name == "build":
            sub.add_argument("--jobs", type=int, default=2)
    verify = commands.add_parser("verify", help="Compare source, configuration and packaged editor")
    for name in ("source", "build", "editor"):
        verify.add_argument("--" + name, required=True, type=Path)
    try:
        print(json.dumps(dict(success=True, result=execute(parser.parse_args()))))
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError, tarfile.TarError) as error:
        print(json.dumps(dict(success=False, error=str(error))))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
