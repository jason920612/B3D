"""Build a relocatable B3D authoring launcher next to editor/."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent


def windows(entry):
    with tempfile.TemporaryDirectory(prefix="jetty-") as folder:
        work = Path(folder)
        if ')JETTY"' in entry:
            raise ValueError("unexpected C++ raw-string delimiter")
        header = 'constexpr wchar_t entry[] = LR"JETTY(' + entry + ')JETTY";\n'
        (work / "entry.hpp").write_text(header, encoding="utf-8", newline="\n")
        shutil.copyfile(HERE / "main.cpp", work / "main.cpp")
        subprocess.run(["cl.exe", "/nologo", "/W4", "/WX", "/std:c++17", "/O1", "/EHsc",
                        "/MT", "/Brepro", "/utf-8", "main.cpp", "/Fe:b3d.exe", "/link",
                        "/INCREMENTAL:NO", "/Brepro", "/MACHINE:X64", "/SUBSYSTEM:CONSOLE"],
                       cwd=work, stdout=sys.stderr, check=True)
        return (work / "b3d.exe").read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="Parent directory of editor/")
    parser.add_argument("--verify", action="store_true", help="Rebuild and compare without writing")
    args = parser.parse_args()
    entry = (HERE / "entry.py").read_text(encoding="utf-8")
    if sys.platform == "win32":
        app, data = args.destination / "b3d.exe", windows(entry)
    elif sys.platform == "linux":
        app, data = args.destination / "b3d", entry.encode("utf-8")
    else:
        parser.error("Use Windows x64 or Linux x64")
    if args.verify:
        if app.read_bytes() != data or (sys.platform == "linux" and not app.stat().st_mode & 0o100):
            parser.error("Launcher mismatch")
    else:
        app.parent.mkdir(parents=True, exist_ok=True)
        with app.open("xb") as stream:
            stream.write(data)
        if sys.platform == "linux":
            app.chmod(0o755)
    print(json.dumps({"launcher": app.name, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}))


if __name__ == "__main__":
    main()
