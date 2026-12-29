"""Build only the optional M20 repository client, on its native platform."""
from __future__ import annotations

import argparse
from hashlib import file_digest
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import venv


ROOT = Path(__file__).resolve().parents[1]
LOCK = Path(__file__).with_name("requirements-m20-updater.txt")
SOURCES = ("__init__", "m20_update", "m20_stage", "m20_trust", "m20_transfer", "m20_archive", "m20_delta")
WINDOWS = sys.platform == "win32"
SYSTEM = "windows" if WINDOWS else "linux"
NAME = "b3d-update"
RUNTIME = ("tuf", "securesystemslib", "cryptography", "urllib3", "cffi", "pycparser")
EXCLUDE = ("test", "tests", "unittest", "pytest", "tkinter", "idlelib", "pip", "setuptools",
           "_distutils_hack", "sitecustomize", "usercustomize", "readline")


def sha(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def notices(bundle, run, python):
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
    packages = [*RUNTIME, "pyinstaller", "pyinstaller-hooks-contrib", "packaging"]
    entries = json.loads(run(python, "-I", "-c", """
import importlib.metadata, json, sys
print(json.dumps({name: {str(f): str(f.locate()) for f in importlib.metadata.files(name)
                         if f.name.lower().startswith(("license", "copying", "notice"))}
                  for name in sys.argv[1:]}))
""", *packages))
    for package, paths in entries.items():
        if not paths:
            raise RuntimeError(f"No license for {package}")
        for relative, original in paths.items():
            target = root / package / relative
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(original, target)


def audit(bundle, names):
    expected = {"b3d" if s == "__init__" else "b3d." + s for s in SOURCES}
    actual = {s for s in names if s == "b3d" or s.startswith("b3d.")}
    required = {"tuf.ngclient.updater", "securesystemslib.signer",
                "cryptography.hazmat.primitives.asymmetric.ed25519"}
    if actual != expected or required.difference(names):
        raise RuntimeError(f"Unexpected module set: {actual ^ expected}, {required.difference(names)}")
    if any(set(EXCLUDE) & set(name.split(".")) for name in names):
        raise RuntimeError("Unexpected test or development imports")
    result = {}
    for path in sorted(bundle.rglob("*")):
        if not path.resolve(strict=True).is_relative_to(bundle):
            raise RuntimeError(f"External library link: {path}")
        if not path.is_file():
            continue
        relative = path.relative_to(bundle)
        if ({"test", "tests"} & set(relative.parts) or
                path.suffix.lower() in {".key", ".pem", ".p12", ".pfx", ".der", ".crt", ".pub", ".py"}):
            raise RuntimeError(f"Unexpected bundle input: {relative}")
        result[relative.as_posix()] = sha(path)
    return result


def build(out):
    version = (3, 11) if WINDOWS else (3, 14)
    if (sys.platform not in ("win32", "linux") or sys.version_info[:2] != version
            or platform.machine().lower() not in ("amd64", "x86_64") or sys.maxsize < 2**32):
        raise RuntimeError("Use CPython 3.11 Windows x64 or CPython 3.14 Linux x64")
    dest = out / "dist" / NAME
    if dest.exists() or (out / "report.json").exists():
        raise FileExistsError("Select a fresh output directory with --output")
    out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="b3d-updater-") as temp, (out / "build.log").open("xb") as log:
        scratch = Path(temp)
        source = scratch / "src"
        package = source / "b3d"
        package.mkdir(parents=True)
        for name in SOURCES:
            shutil.copyfile(ROOT / "b3d" / (name + ".py"), package / (name + ".py"))
        inputs = {p.name: sha(p) for p in sorted(package.iterdir())}
        entry = source / "entry.py"
        entry.write_text("from b3d.m20_update import main\nraise SystemExit(main())\n", encoding="ascii")
        env = scratch / "venv"
        venv.EnvBuilder(with_pip=True).create(env)
        python = env / ("Scripts/python.exe" if WINDOWS else "bin/python")

        def run(*args):
            command = list(map(str, args))
            log.write((json.dumps(command) + "\n").encode())
            log.flush()
            proc = subprocess.run(command, cwd=source, stdout=subprocess.PIPE, stderr=log,
                                  env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(scratch / "cache"),
                                       "PYTHONNOUSERSITE": "1", "PYTHONPATH": ""})
            log.write(proc.stdout)
            log.flush()
            proc.check_returncode()
            return proc.stdout

        py = (python, "-I", "-m")
        run(*py, "pip", "--isolated", "install", "--disable-pip-version-check", "--require-hashes",
            "--index-url", "https://pypi.org/simple", "--only-binary=:all:", "-r", LOCK)
        run(*py, "pip", "check")
        deps = json.loads(run(*py, "pip", "list", "--disable-pip-version-check", "--format=json"))
        args = ["PyInstaller", "--onedir", "--noupx", "--name", NAME, "--paths", source]
        for module in EXCLUDE:
            args.extend(["--exclude-module", module])
        for module in RUNTIME:
            args.extend(["--copy-metadata", module])
        run(*py, *args, entry)
        pyz, = (source / "build" / NAME).glob("PYZ-*.pyz")
        names = json.loads(run(python, "-I", "-c",
                               "from PyInstaller.loader.pyimod01_archive import ZlibArchiveReader;"
                               "import json,sys;print(json.dumps(sorted(ZlibArchiveReader(sys.argv[1]).toc)))",
                               pyz))
        compiled = source / "dist" / NAME
        notices(compiled, run, python)
        files = audit(compiled, names)
        shutil.copytree(compiled, dest, symlinks=True)
        if files != audit(dest, names):
            raise RuntimeError("Copied bundle differs from build")
        versions = {d["name"].lower(): d["version"] for d in deps}
        metadata = {d.name.lower(): d.version for d in
                    importlib.metadata.distributions(path=[str(dest / "_internal")])}
        if any(metadata.get(name) != versions[name] for name in RUNTIME):
            raise RuntimeError("Runtime package metadata missing")
        exe = dest / (NAME + (".exe" if WINDOWS else ""))
        result = json.loads(subprocess.check_output([exe, "capabilities"], cwd=scratch, timeout=45))
        caps = result["result"]
        if (not result["success"] or caps["role"] != "repository-client" or
                caps["platform"] != SYSTEM + "-x64" or caps["publication"] is not False):
            raise RuntimeError("Unexpected client capabilities")
        if any(sha(ROOT / "b3d" / name) != digest for name, digest in inputs.items()):
            raise RuntimeError("Source changed during build")
        report = dict(python=sys.version, platform=platform.platform(), requirements_sha256=sha(LOCK),
                      script_sha256=sha(Path(__file__)), inputs=inputs, dependencies=deps,
                      capabilities=caps, files=files, metadata=metadata, executable_sha256=sha(exe), passed=True)
        (out / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
        print(exe, report["executable_sha256"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / ".runtime/m20/updater-build" / SYSTEM)
    build(parser.parse_args().output.resolve())
