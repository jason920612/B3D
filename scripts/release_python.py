"""Prepare the official CPython 3.11.9 x64 embedded runtime for a B3D stage.

Run with the build machine's Python.  The installed layout must be
<app>/.runtime/python, with b3d/ and scripts/ directly under <app>.
"""

import hashlib
from io import BytesIO
from pathlib import Path
import tempfile
import urllib.request
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".runtime" / "m5"
NAME = "python-3.11.9-embed-amd64.zip"
URL = f"https://www.python.org/ftp/python/3.11.9/{NAME}"
# Release metadata https://www.python.org/api/v2/downloads/release_file/4722/
# Archive verified against the published byte count and MD5, then SHA-256 pinned.
SHA256 = "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b"
SIZE = 11_249_023

# Embedded Python ignores environment flags.  sitecustomize runs before every
# -m invocation including detached workers and multiprocessing spawn.  Loading
# it directly from a zip prevents even its first import writing a cache file.
BOOT = b"""import sys
sys.dont_write_bytecode = True
for stream in (sys.stdin, sys.stdout, sys.stderr):
    if hasattr(stream, 'reconfigure'):
        stream.reconfigure(encoding='utf-8')
"""
# The trailing slash is significant to Windows' _pth resolver.
PATHS = ("python311.zip", ".", "b3d_boot.zip", "../../", "../../scripts", "import site")


def prepare(cache=CACHE):
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / NAME
    destination = cache / "python"
    if archive.exists():
        data = archive.read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=90) as response:
            data = response.read(SIZE + 1)
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError(f"CPython archive does not match the pinned release: {archive}")
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        temp = Path(directory)
        if not archive.exists():
            pending = temp / NAME
            pending.write_bytes(data)
            pending.rename(archive)
        stage = temp / "runtime"
        with ZipFile(BytesIO(data)) as zipped:
            zipped.extractall(stage)
        (stage / "python311._pth").write_bytes(("\r\n".join(PATHS) + "\r\n").encode("ascii"))
        # _pth alone ignores PYTHONPATH but "import site" can still add the
        # roaming per-user package directory in CPython 3.11, including .pth hooks.
        (stage / "pyvenv.cfg").write_bytes(b"include-system-site-packages = false\r\n")
        with ZipFile(stage / "b3d_boot.zip", "w") as boot:
            boot.writestr(ZipInfo("sitecustomize.py"), BOOT)
        if destination.exists():
            def inventory(folder):
                return {f.name: hashlib.sha256(f.read_bytes()).digest()
                        for f in folder.iterdir() if f.is_file()}
            if (destination.is_symlink() or not destination.is_dir()
                    or any(not f.is_file() or f.is_symlink() for f in destination.iterdir())
                    or inventory(stage) != inventory(destination)):
                raise FileExistsError(f"Existing runtime differs, preserve it and use a fresh cache: {destination}")
        else:
            stage.rename(destination)
    return destination


if __name__ == "__main__":
    print(prepare())
