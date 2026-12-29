"""在現有虛擬環境離線建置 b3d-handover 或 b3d-fleet，不安裝或更新環境中的套件。"""
from __future__ import annotations

import argparse
from hashlib import file_digest
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
LOCK = Path(__file__).with_name("requirements-m20-handover.txt")
BASE = ROOT / ".runtime/m20/handover-build"
WINDOWS = sys.platform == "win32"
SYSTEM = "windows" if WINDOWS else "linux"
NAME = "b3d-handover"
SOURCES = ("__init__", "m20_handover", "m20_server_package", "m20_stage", "m20_archive")
EXCLUDE = ("test", "tests", "unittest", "pytest", "tkinter", "idlelib", "pip", "setuptools",
           "_distutils_hack", "sitecustomize", "usercustomize", "readline",
           "tuf", "securesystemslib", "cryptography", "urllib3", "cffi", "pycparser")


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def dependencies():
    result = []
    for line in LOCK.read_text(encoding="ascii").splitlines():
        if not line or line.startswith("#") or ("sys_platform" in line and not WINDOWS):
            continue
        name, version = line.split()[0].split("==")
        if metadata.version(name) != version:
            raise RuntimeError(f"Expected {name}=={version}")
        result.append(dict(name=name, version=version))
    return result


def notices(bundle, deps):
    root = bundle / "licenses"
    root.mkdir()
    if WINDOWS:
        shutil.copyfile(Path(sys.base_prefix) / "LICENSE.txt", root / "CPython.txt")
    else:
        shutil.copyfile("/usr/share/doc/libpython3.14-stdlib/copyright", root / "CPython.txt")
        for library in sorted((bundle / "_internal").glob("lib*.so*")):
            owner = subprocess.run(["dpkg-query", "-S", "/usr/lib/x86_64-linux-gnu/" + library.name],
                                   capture_output=True, text=True)
            if owner.returncode == 0:
                package = owner.stdout.split(":")[0]
                shutil.copyfile(Path("/usr/share/doc") / package / "copyright", root / (package + ".txt"))
    for dep in deps:
        name = dep["name"]
        paths = [f for f in metadata.files(name) if f.parts[0].endswith(".dist-info")
                 and f.name.lower().startswith(("license", "copying", "notice"))]
        if not paths:
            raise RuntimeError(f"No license for {name}")
        for item in paths:
            target = root / name / item.name
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(item.locate(), target)


def audit(bundle, modules):
    expected = {"b3d" if name == "__init__" else "b3d." + name for name in SOURCES}
    actual = {name for name in modules if name == "b3d" or name.startswith("b3d.")}
    if actual != expected or any(set(EXCLUDE) & set(name.split(".")) for name in modules):
        raise RuntimeError(f"Unexpected modules, see build.log: {actual ^ expected}")
    result = {}
    for path in sorted(bundle.rglob("*")):
        if not path.resolve(strict=True).is_relative_to(bundle):
            raise RuntimeError(f"External library link: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(bundle)
        if ({"test", "tests"} & set(relative.parts) or path.name.startswith("b3d-server") or
                path.suffix.lower() in {".key", ".pem", ".p12", ".pfx", ".der", ".crt", ".pub", ".py"}):
            raise RuntimeError(f"Unexpected bundle input: {relative}")
        result[relative.as_posix()] = sha(path)
    return result


# SetDllDirectoryW affects the entire process. Keep one native environment for
# all fleet workers, restoring the frozen DLL path only after the pool exits.
FLEET_ENTRY = """from contextlib import nullcontext
from b3d import m20_handover, m20_fleet

native_environment = m20_handover.native_environment
with native_environment() as env:
    m20_handover.native_environment = lambda: nullcontext(env)
    try:
        raise SystemExit(m20_fleet.main())
    finally:
        m20_handover.native_environment = native_environment
"""


def build(out, tools):
    version = (3, 11) if WINDOWS else (3, 14)
    if (sys.prefix == sys.base_prefix or sys.platform not in ("win32", "linux")
            or sys.version_info[:2] != version or platform.machine().lower() not in ("amd64", "x86_64")
            or sys.maxsize < 2**32):
        raise RuntimeError("Use an existing CPython 3.11 Windows x64 or CPython 3.14 Linux x64 virtualenv")
    if tools:
        sys.path.insert(0, str(tools))
    deps = dependencies()
    if BASE.resolve() != BASE or not out.is_relative_to(BASE):
        raise ValueError(f"Output must be under {BASE}")
    out.mkdir(parents=True, exist_ok=False)
    dest = out / "dist" / NAME
    with TemporaryDirectory(dir=out, prefix="work-") as tmp, (out / "build.log").open("xb") as log:
        scratch = Path(tmp)
        source = scratch / "src"
        package = source / "b3d"
        package.mkdir(parents=True)
        for name in SOURCES:
            shutil.copyfile(ROOT / "b3d" / (name + ".py"), package / (name + ".py"))
        inputs = {p.name: sha(p) for p in sorted(package.iterdir())}
        entry = source / "entry.py"
        entry.write_text(FLEET_ENTRY if NAME == "b3d-fleet" else
                         "from b3d.m20_handover import main\nraise SystemExit(main())\n", encoding="ascii")
        env = {**os.environ, "PYINSTALLER_CONFIG_DIR": str(scratch / "cache"),
               "PYTHONNOUSERSITE": "1", "PYTHONPATH": str(tools) if tools else "",
               "PYTHONDONTWRITEBYTECODE": "1", "TMP": tmp, "TEMP": tmp, "TMPDIR": tmp}

        def run(*args):
            command = [sys.executable, "-s", "-B", *map(str, args)]
            log.write((json.dumps(command) + "\n").encode())
            log.flush()
            proc = subprocess.run(command, cwd=source, stdout=subprocess.PIPE, stderr=log, env=env)
            log.write(proc.stdout)
            log.flush()
            proc.check_returncode()
            return proc.stdout

        args = ["-m", "PyInstaller", "--onedir", "--noupx", "--name", NAME, "--paths", source]
        for module in EXCLUDE:
            args.extend(["--exclude-module", module])
        run(*args, entry)
        pyz, = (source / "build" / NAME).glob("PYZ-*.pyz")
        modules = json.loads(run("-c",
                                 "from PyInstaller.loader.pyimod01_archive import ZlibArchiveReader;"
                                 "import json,sys;print(json.dumps(sorted(ZlibArchiveReader(sys.argv[1]).toc)))",
                                 pyz))
        compiled = source / "dist" / NAME
        notices(compiled, deps)
        files = audit(compiled, modules)
        shutil.copytree(compiled, dest, symlinks=True)
        if files != audit(dest, modules):
            raise RuntimeError("Copied bundle differs from build")
        exe = dest / (NAME + (".exe" if WINDOWS else ""))
        caps = json.loads(subprocess.check_output([exe, "capabilities"], cwd=scratch, timeout=45))
        if NAME == "b3d-fleet":
            if (caps["host"] != "local" or caps["publication"] is not False or caps["protocol"] != "1.0"
                    or caps["max_group_size"] != 32 or caps["max_worlds"] is not None
                    or set(caps["commands"]) != {"init", "run", "inspect", "cancel"}):
                raise RuntimeError("Unexpected fleet capabilities")
        elif (caps["host"] != "local" or caps["platform"] != SYSTEM + "-x64" or not caps["frozen"]
                or caps["publication"] is not False or caps["protocol"] != "1.0"
                or not {"drain", "switch", "recover"}.issubset(caps["commands"])):
            raise RuntimeError("Unexpected handover capabilities")
        if any(sha(ROOT / "b3d" / name) != digest for name, digest in inputs.items()):
            raise RuntimeError("Source changed during build")
        report = dict(python=sys.version, platform=platform.platform(), requirements_sha256=sha(LOCK),
                      script_sha256=sha(Path(__file__)), inputs=inputs, dependencies=deps,
                      capabilities=caps, files=files, metadata={}, executable_sha256=sha(exe), passed=True)
        if NAME == "b3d-fleet":
            report.update(target=SYSTEM + "-x64", entry_sha256=sha(entry))
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
        print(exe, report["executable_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--fleet", action="store_true", help="Build standalone multi-server CLI")
    parser.add_argument("--tools", type=Path, help="Optional existing pip --target tool directory")
    args = parser.parse_args()
    if args.fleet:
        NAME = "b3d-fleet"
        SOURCES += ("m20_fleet",)
        BASE = ROOT / ".runtime/m20/fleet-portable"
        if args.output and args.output.resolve().parent.parent.name == "fleet-portable":
            BASE = args.output.resolve().parent.parent
    args.output = args.output or BASE / "final" / SYSTEM
    build(args.output.resolve(), args.tools.resolve() if args.tools else None)
