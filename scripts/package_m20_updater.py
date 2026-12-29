"""Create local-only companion archives from the two checked PyInstaller directories."""
import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from b3d import m20_archive as arc


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def check(ok,reason):
    if not ok:
        raise ValueError(reason)


def pack(source,output):
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as scratch:
        ready=Path(scratch)/"updater"
        ready.mkdir()
        report={"external_distribution":False,"products":{}}
        for system,extension,executable in (("windows","zip","b3d-update.exe"),("linux","tar.gz","b3d-update")):
            path=source/system
            build=json.loads((path/"report.json").read_bytes())
            folder=path/"dist/b3d-update"
            check(build["passed"] and build["capabilities"]["platform"]==system+"-x64",system)
            check(build["files"][executable]==build["executable_sha256"],"entrypoint")
            check(build["script_sha256"]==sha(ROOT/"scripts/build_m20_updater.py"),"builder")
            check(build["requirements_sha256"]==sha(ROOT/"scripts/requirements-m20-updater.txt"),"requirements")
            for name,expected in build["inputs"].items():
                check(sha(ROOT/"b3d"/name)==expected,name)
            entries={}
            for name,expected in build["files"].items():
                arc._validate_name(name)
                p=folder/name
                check(p.resolve().is_relative_to(folder.resolve()) and sha(p)==expected,name)
                entries["b3d-update/"+name]=(p,0o755 if name==executable else 0o644,"client")
            check(any(name.startswith("licenses/") for name in build["files"]),"license files")
            for doc in ("M20_UPDATE.md","M20_TRUST.md","M20_TRANSFER.md"):
                entries["b3d-update/"+doc]=(ROOT/"docs/game"/doc,0o644,"docs")
            entries["b3d-update/requirements-m20-updater.txt"]=(ROOT/"scripts/requirements-m20-updater.txt",0o644,"docs")
            entries["b3d-update/build.json"]=(path/"report.json",0o644,"docs")
            target=ready/f"b3d-update-{system}-x64.{extension}"
            rows=arc._inventory(entries)
            arc._write(target,entries,rows,system+"-x64")
            seen={}
            for name,mode,stream,size in arc._members(target,system+"-x64"):
                check(name not in seen,name)
                seen[name]=(mode,size,hashlib.sha256(stream.read()).hexdigest())
            check(seen=={r["path"]:(r["mode"],r["size"],r["sha256"]) for r in rows},"archive")
            for name,expected in build["files"].items():
                check(seen["b3d-update/"+name][2]==expected,name)
            report["products"][target.name]=dict(files=len(rows),size=target.stat().st_size,
                sha256=sha(target),executable_sha256=build["executable_sha256"])
        (ready/"manifest.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")
        (ready/"SHA256SUMS").write_text("".join(f"{sha(f)}  {f.name}\n" for f in sorted(ready.iterdir())),
                                          encoding="ascii",newline="\n")
        ready.rename(output)
    print(json.dumps(report))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    pack(args.source.resolve(),args.output.resolve())
