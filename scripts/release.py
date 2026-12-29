"""製作 Windows x64 可攜套件，並保留內容一致的工作區外安裝來源。"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".runtime/m5"
DIST = ROOT / "dist"
VERSION = "0.5.0"
PLATFORM = "windows-x64"
FLAVORS = ("core", "full")
# 僅收錄產品原始碼、正式範例、文件及重現用腳本。明確排除開發工作空間與驗收資料。
SCRIPTS = ("assets_demo batch_demo check_scene collab_demo collab_probe creative_demo demo "
           "m2_demo m4_core m4_demo_scenic m4_demo showcase_design showcase_film "
           "showcase_render showcase_tool showcase sim_demo tool_demo migration_demo world_tool_demo").split()
EXAMPLES = ("city/lock.json city/protocol.json city/world.json engine/core/broken.patch "
            "engine/core/fix.patch engine/core/probe.py engine/core/README.md engine/core/road.patch "
            "engine/extension/b3d_road.py engine/extension/road.cpp showcase/canopy/manifest.json "
            "simulation/bounce.json tools/road/manifest.json tools/road/workflow.json world-tools/world.json start/lighthouse.json").split()


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def prep_inputs(full):
    """取得已釘選的發行原件。已有的快取若異常則保留並停止。"""
    upstream = json.loads((ROOT / "packaging/notices/upstreams.json").read_text("utf-8"))
    if full:
        blender = upstream["blender"]
        for url, sha, parent in (
            (blender["archive_url"], blender["archive_sha256"], CACHE),
            (blender["source_url"], blender["source_sha256"], ROOT / ".runtime/m4"),
        ):
            parent.mkdir(parents=True, exist_ok=True)
            path = parent / url.split("/")[-1]
            if not path.exists():
                with tempfile.TemporaryDirectory(dir=parent) as temp:
                    part = Path(temp) / path.name
                    with urllib.request.urlopen(url, timeout=120) as src, part.open("xb") as out:
                        shutil.copyfileobj(src, out, 1 << 20)
                    if digest(part) != sha:
                        raise ValueError(f"發行檔摘要不符 {url}")
                    part.rename(path)
            elif digest(path) != sha:
                raise ValueError(f"快取摘要不符 {path}")
    for script in ("scripts/release_python.py", "scripts/release_launcher.py",
                   "packaging/installer/build.py"):
        subprocess.run([sys.executable, str(ROOT / script)], check=True, cwd=ROOT)
    return CACHE / upstream["blender"]["archive_url"].split("/")[-1]


def blender_files(archive, dest):
    with zipfile.ZipFile(archive) as package:
        for item in package.infolist():
            if item.is_dir():
                continue
            folder, sep, name = item.filename.partition("/")
            if not sep or folder != archive.stem or any(s in ("", ".", "..") for s in name.split("/")):
                raise ValueError(f"無效的官方封裝路徑 {item.filename}")
            if name.lower().endswith((".pdb", ".pyc")) or "__pycache__" in name.split("/"):
                continue
            out = dest / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with package.open(item) as src, out.open("xb") as dst:
                shutil.copyfileobj(src, dst, 1 << 20)


def source_files(root=ROOT):
    yield root / "README.md"
    for pattern in ("b3d/*.py", "docs/*.md", "schemas/*.json"):
        yield from sorted(root.glob(pattern))
    for script in SCRIPTS:
        yield root / "scripts" / f"{script}.py"
    for name in EXAMPLES:
        yield root / "examples" / name


def stage_common(dest, preview):
    for src in source_files():
        if src.is_symlink() or not src.resolve().is_relative_to(ROOT):
            raise ValueError(f"不可用連結納入來源 {src}")
        target = dest / src.relative_to(ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)
    shutil.copyfile(dest / "docs/M5_START.md", dest / "START-HERE.md")
    for name in ("b3d.exe", "b3d.cmd"):
        shutil.copyfile(CACHE / "launcher" / name, dest / name)
    for name in ("setup.exe", "setup.cmd"):
        shutil.copyfile(ROOT / "packaging/installer" / name, dest / name)
    shutil.copytree(CACHE / "python", dest / ".runtime/python")
    for name in ("engine_install", "migration", "m5cli"):
        if not (dest / "b3d" / (name + ".py")).is_file():
            raise ValueError(f"缺少 {name}")
    if not preview and not (dest / "docs/M5_INSTALL.md").is_file():
        raise ValueError("缺少安裝指南")


def manifest(stage, flavor, preview=False):
    files = []
    seen = set()
    for file in sorted(stage.rglob("*"), key=lambda x: x.as_posix()):
        if file.is_symlink():
            raise ValueError(f"封裝中不可含有連結 {file}")
        if not file.is_file() or file == stage / "manifest.json":
            continue
        rel = file.relative_to(stage)
        if (set(rel.parts) & {".b3d", "__pycache__", ".git"}
                or rel.suffix.lower() in (".pyc", ".pdb") or rel.as_posix().casefold() in seen):
            raise ValueError(f"不應打包的檔案 {rel}")
        seen.add(rel.as_posix().casefold())
        files.append(dict(path=rel.as_posix(), size=file.stat().st_size, sha256=digest(file)))
    data = dict(format_version=1, product="B3D", version=VERSION, platform=PLATFORM,
                edition=flavor, preview=preview, files=files)
    target = stage / "manifest.json"
    target.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8", newline="\n")
    return data


def stage(dest, flavor, common, archive, preview):
    shutil.copytree(common, dest)
    if flavor == "full":
        blender_files(archive, dest / ".runtime/blender")
    subprocess.run([sys.executable, str(ROOT / "scripts/notices.py"),
                    "--stage", str(dest), "--flavor", flavor], check=True)
    data = manifest(dest, flavor, preview)
    print(f"{flavor}: {len(data['files'])} files", flush=True)
    return data


def archive_stage(stage, target, data):
    # 只根據凍結清單發行，寫入時重新計算每個來源的摘要。
    frozen = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    files = [{"path": "manifest.json", "sha256": hashlib.sha256(frozen).hexdigest()}, *data["files"]]
    with zipfile.ZipFile(target, "x", allowZip64=True) as archive:
        for entry in files:
            src = stage / entry["path"]
            info = zipfile.ZipInfo(entry["path"], date_time=(2020, 1, 1, 0, 0, 0))
            info.create_system = 0
            info.external_attr = 0x20
            if src.suffix.lower() not in (".xz", ".zip", ".png", ".jpg", ".zst", ".exr", ".mp4"):
                info.compress_type = zipfile.ZIP_DEFLATED
                info._compresslevel = 1
            h = hashlib.sha256()
            with src.open("rb") as source, archive.open(info, "w") as dest:
                while block := source.read(1 << 20):
                    dest.write(block)
                    h.update(block)
            if h.hexdigest() != entry["sha256"]:
                raise ValueError(f"打包時內容已變動 {src}")
    with zipfile.ZipFile(target) as archive:
        if archive.namelist() != [entry["path"] for entry in files]:
            raise ValueError(f"封裝目錄與清單不一致 {target}")
        corrupt = archive.testzip()
        if corrupt:
            raise ValueError(f"壓縮檔驗證失敗 {corrupt}")
    checksum = digest(target)
    target.with_suffix(".zip.sha256").write_text(
        f"{checksum}  {target.name}\n", encoding="ascii", newline="\n")
    print(f"{target.name}  {target.stat().st_size} bytes  {checksum}", flush=True)


def build(preview=False, stage_only=False):
    CACHE.mkdir(parents=True, exist_ok=True)
    archive = prep_inputs(full=True)
    with tempfile.TemporaryDirectory(dir=CACHE, prefix="release-") as tmp:
        work = Path(tmp)
        frozen = work / "common"
        stage_common(frozen, preview)
        staged = {}
        for flavor in FLAVORS:
            folder = work / "stage" / flavor
            data = stage(folder, flavor, frozen, archive, preview)
            # 以產品本身的 entrypoint 測試，不以開發用 Python 取代。
            env = dict(os.environ)
            for name in ("PYTHONPATH", "PYTHONHOME", "B3D_BLENDER", "B3D_CHANNEL"):
                env.pop(name, None)
            env["PATH"] = os.path.join(os.environ["SystemRoot"], "System32")
            output = subprocess.check_output([folder / "b3d.exe", "--version", "--json"],
                                             env=env, cwd=work)
            if json.loads(output)["result"]["version"] != VERSION:
                raise ValueError("啟動器版本與清單不符")
            staged[flavor] = data
        # 不覆蓋或刪除先前測試者在 stage 建立的檔案。
        existing = CACHE / "stage"
        if existing.exists():
            existing.rename(CACHE / ("old-preview-" + uuid.uuid4().hex))
        (work / "stage").rename(existing)
        print("Stage ready", flush=True)
        if not (preview or stage_only):
            for flavor, data in staged.items():
                target = work / f"B3D-{VERSION}-{PLATFORM}-{flavor}.zip"
                archive_stage(existing / flavor, target, data)
        for item in work.glob("B3D-*.zip*"):
            item.replace(DIST / item.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--preview", action="store_true", help="預演安裝目錄，不發布 ZIP")
    flags.add_argument("--stage-only", action="store_true", help="僅產生完整安裝目錄，不發布 ZIP")
    options = parser.parse_args()
    build(options.preview, options.stage_only)
