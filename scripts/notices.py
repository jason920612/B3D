"""Stage pinned third-party notices and the matching Blender source archive."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "packaging" / "notices"


def digest(file: Path) -> str:
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def require(file: Path, expected: str) -> None:
    if not file.is_file() or digest(file) != expected:
        raise ValueError(f"Missing or unexpected release input: {file}")


def stage_notices(stage: Path, flavor: str) -> None:
    upstreams = json.loads((DATA / "upstreams.json").read_text(encoding="utf-8"))
    selected = {"python": upstreams["python"]}
    engine = stage / ".runtime" / "blender"
    if flavor == "full":
        selected["blender"] = upstreams["blender"]
    elif engine.exists() or (stage / "notices" / "sources").exists():
        raise ValueError("Core stage contains Blender data. Prepare a clean stage.")
    for item in selected.values():
        for name, sha in item["runtime_sha256"].items():
            require(stage / name, sha)

    text = (DATA / "python.md").read_text(encoding="utf-8")
    if flavor == "full":
        blender = selected["blender"]
        files = [engine / "copyright.txt"]
        files.extend(f for f in (engine / "license").rglob("*") if f.is_file())
        index = {f.relative_to(engine).as_posix(): digest(f) for f in files}
        canonical = json.dumps(index, sort_keys=True, separators=(",", ":")).encode()
        if hashlib.sha256(canonical).hexdigest() != blender["notice_set_sha256"]:
            raise ValueError("Blender license set differs from the pinned release.")
        blender["notices_sha256"] = index
        target = stage / blender["source_file"]
        source = ROOT / ".runtime" / "m4" / target.name
        require(source, blender["source_sha256"])
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        require(target, blender["source_sha256"])
        text += "\n" + (DATA / "blender.md").read_text(encoding="utf-8")
    else:
        text += "\n本精簡包不附 Blender。請在所選的外接引擎目錄查閱該版本的授權與來源資料。\n"

    (stage / "notices").mkdir(exist_ok=True)
    manifest = {"format": 1, "platform": "windows-x64", "flavor": flavor, "components": selected}
    (stage / "notices" / "components.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8", newline="\n")
    (stage / "NOTICE.md").write_text(text, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--flavor", choices=("core", "full"), required=True)
    args = parser.parse_args()
    stage_notices(args.stage.resolve(strict=True), args.flavor)
