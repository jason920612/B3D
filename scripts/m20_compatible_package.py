"""以兩平台實際建置和既有安裝器產生供專服交接用的本機候選。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20_archive as archive, m20_stage
from b3d.m20 import file_digest
from b3d.m20_server_package import _check_network


BASE = ROOT / "dist/B3D-M20-preview-17b4d51a"
PIN = "66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec"
PLATFORMS = {"windows": ".exe", "linux": ""}


def server_row(raw, pin, system):
    if archive._digest(raw) != pin:
        raise ValueError("發行索引摘要不符。")
    data = json.loads(raw, object_pairs_hook=m20_stage._object)
    row, = [p for p in data["packages"]
            if p["platform"] == system + "-x64" and p["product"] == "server"]
    return m20_stage._index(raw, pin, row)


def collect(root, temp, raw, system, suffix):
    old_release, data, row = server_row(raw, PIN, system)
    contract = data["compatibility"]["network"]
    package = BASE / row["filename"]
    snapshot = temp / row["filename"]
    m20_stage._regular(package)
    shutil.copyfile(package, snapshot)
    manifest = archive.verify(snapshot, row)
    old = m20_stage._expected(row, manifest)
    src = root / system
    dest = temp / "inputs" / system
    dest.mkdir(parents=True)
    server, installer = "b3d-server" + suffix, "b3d-install" + suffix
    for name in ("CMakeCache.txt", "b3d-modules.txt", "handshake.json", server):
        m20_stage._regular(src / name)
        shutil.copyfile(src / name, dest / name)
        if file_digest(src / name) != file_digest(dest / name):
            raise ValueError(f"{system} 建置輸入已變動 {name}")
    cache = (dest / "CMakeCache.txt").read_bytes().splitlines()
    if (b"CMAKE_BUILD_TYPE:STRING=Release" not in cache or b"B3D_SERVER_ONLY:BOOL=ON" not in cache
            or b"network" not in (dest / "b3d-modules.txt").read_bytes().splitlines()):
        raise ValueError(f"{system} 需要具備 network 的 Release 專服建置。")
    _check_network(contract, dest / "handshake.json")
    if old[server]["sha256"] == file_digest(dest / server):
        raise ValueError(f"{system} 專服執行碼未變動。")
    for name, mode, stream, _ in archive._members(snapshot, row["platform"]):
        if name == installer and mode == 0o755:
            with (dest / installer).open("xb") as out:
                shutil.copyfileobj(stream, out)
    if file_digest(dest / installer) != old[installer]["sha256"]:
        raise ValueError(f"{system} 安裝工具摘要不符。")
    return {"previous_release": old_release, "previous_archive": row["artifact_id"],
            "previous_server": old[server]["sha256"],
            "files": {p.name: file_digest(p) for p in sorted(dest.iterdir())}}


def build(root):
    inputs, candidate = root / "inputs", root / "candidate"
    if any(p.exists() for p in (inputs, candidate)):
        raise FileExistsError("請保留現有建置，另選只含兩平台建置的新目錄。")
    raw = (BASE / "index.json").read_bytes()
    with TemporaryDirectory(dir=root) as folder:
        temp = Path(folder)
        records = {system: collect(root, temp, raw, system, suffix)
                   for system, suffix in PLATFORMS.items()}
        m20_stage._publish(temp / "inputs", inputs)
    subprocess.run([sys.executable, "-B", ROOT / "scripts/m20_candidate.py", candidate,
                    "--windows-x64", inputs / "windows", "--linux-x64", inputs / "linux",
                    "--products", "server"], cwd=ROOT, check=True)
    packages = candidate / "packages"
    new = (packages / "index.json").read_bytes()
    digest = archive._digest(new)
    for system, suffix in PLATFORMS.items():
        release, index, row = server_row(new, digest, system)
        if (len(index["packages"]) != 2 or index["external_distribution"] is not False
                or index["compatibility"]["network"] != json.loads(raw)["compatibility"]["network"]):
            raise ValueError("候選平台、發行範圍或契約有誤。")
        inventory = m20_stage._expected(row, archive.verify(packages / row["filename"], row))
        for name in ("handshake.json", "b3d-server" + suffix, "b3d-install" + suffix):
            if records[system]["files"][name] != inventory[name]["sha256"]:
                raise ValueError(f"{system} 封裝內容不符 {name}")
        records[system]["archive"] = row["artifact_id"]
    report = dict(previous_index_sha256=PIN, platforms=records, release_id=release,
                  index_sha256=digest, passed=True)
    (candidate / "compatibility.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    print(json.dumps(report))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / ".runtime/m20/handover-compat")
    build(parser.parse_args().root.resolve())
