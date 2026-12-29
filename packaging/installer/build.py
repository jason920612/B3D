"""Build the offline installer without installing SDKs or contacting a package feed."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    framework = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319"
    vs = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio"
    compiler = next(iter(sorted(vs.glob("*/*/MSBuild/Current/Bin/Roslyn/csc.exe"))), framework / "csc.exe")
    options = ["/nologo", "/target:exe", "/platform:x64", "/optimize+", "/debug-",
               "/reference:System.Web.Extensions.dll", "/reference:System.IO.Compression.dll",
               "/reference:System.IO.Compression.FileSystem.dll"]
    if compiler.parent.name == "Roslyn":
        options.append("/deterministic+")
    source = HERE / "setup.cs"
    binary = HERE / "setup.exe"
    stamp = HERE / "setup.cache"
    inputs = digest(source) + digest(compiler) + digest(Path(__file__))
    if not (stamp.exists() and binary.exists() and stamp.read_text() == inputs + digest(binary)):
        with tempfile.TemporaryDirectory(dir=HERE) as tmp:
            built = Path(tmp) / binary.name
            subprocess.run([compiler, *options, "/out:" + str(built), source], cwd=framework, check=True)
            if not binary.exists() or digest(binary) != digest(built):
                built.replace(binary)
        stamp.write_text(inputs + digest(binary))
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    for item in (binary, HERE / "setup.cmd"):
        target = dist / item.name
        if not target.exists() or digest(item) != digest(target):
            shutil.copyfile(item, target)
    print("B3D installer SHA-256", digest(binary))


if __name__ == "__main__":
    main()
