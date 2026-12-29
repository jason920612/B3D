"""驗證本機候選的原封編輯器烘焙，Windows 另以包內 CLI 驗證 DXR。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import m20_bake_common as bake
from m20_preview_report import check_editor_features
from b3d import m20, m20_archive


def verify(candidate, pin, blender):
    system, short, suffix = {
        "win32": ("windows", "win", ".zip"),
        "linux": ("linux", "linux", ".tar.gz"),
    }[sys.platform]
    platform = system + "-x64"
    names = [f"bake-{short}.json"]
    if system == "windows":
        names.append("dxr-report.json")
    for name in names:
        if os.path.lexists(candidate / name):
            raise FileExistsError(candidate / name)

    packages = candidate / "packages"
    index = packages / "index.json"
    raw = index.read_bytes()
    if hashlib.sha256(raw).hexdigest() != pin.lower():
        raise ValueError("索引 SHA-256 不符")
    data = json.loads(raw)
    rid = data.pop("release_id")
    if m20.digest(data) != rid or data["external_distribution"] is not False:
        raise ValueError("本機候選發行身分不符")
    package, = (row for row in data["packages"]
                if row["platform"] == platform and row["product"] == "editor")
    filename = f"b3d-editor-{platform}{suffix}"
    if package["filename"] != filename or package["external_distribution"] is not False:
        raise ValueError("編輯器封裝識別不符")

    with TemporaryDirectory(prefix="m20-author-") as folder:
        work = Path(folder).resolve()
        archive = work / filename
        shutil.copyfile(packages / filename, archive)
        manifest = m20_archive.verify(archive, package)
        files = {row["path"]: row for row in manifest["files"]}
        host = files[".runtime/game/build/b3d-game.exe"]["sha256"]
        reports = {names[0]: bake.run(archive, blender, linux=system == "linux")}
        if system == "windows":
            with bake.extracted_editor() as tmp:
                editor = Path(tmp).resolve() / "editor"
                bake.unpack(archive, editor, linux=False)
                subprocess.run(
                    [sys.executable, "-B", Path(__file__).with_name("m16_dxr.py").resolve(),
                     "--editor", editor, "--debug", "--out", work / names[1]],
                    env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                    stdout=sys.stderr, check=True,
                )
                reports[names[1]] = json.loads((work / names[1]).read_bytes())

        summary = check_editor_features(reports.__getitem__, system, short, files, package, host)
        if index.read_bytes() != raw or bake.digest(packages / filename) != package["artifact_id"]:
            raise ValueError("驗收期間索引或編輯器封裝已變動")
        for name, report in reports.items():
            with (candidate / name).open("x", encoding="utf-8", newline="\n") as output:
                json.dump(report, output, ensure_ascii=False, indent=2)
                output.write("\n")
    return dict(release_id=rid, platform=platform, reports=names, **summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--index-sha256", required=True)
    parser.add_argument("--blender", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(verify(args.candidate.resolve(strict=True), args.index_sha256,
                            args.blender.resolve(strict=True))))
