"""Collect a verified, local-only eight-package preview in dist without replacing a prior build."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from b3d import m20, m20_archive


def stage(source, destination):
    index_path = source/"index.json"
    data = json.loads(index_path.read_bytes())
    identity = data.pop("release_id")
    if m20.digest(data) != identity or data.get("external_distribution") is not False:
        raise ValueError("Expected an intact local preview index")
    expected = {(product, platform): f"b3d-{product}-{platform}" +
                (".zip" if platform=="windows-x64" else ".tar.gz")
                for product, platform in m20.MATRIX}
    if len(data["packages"]) != len(expected):
        raise ValueError("Incomplete preview")
    final = destination/("B3D-M20-preview-"+identity[:8])
    if final.exists():
        raise FileExistsError(final)
    destination.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination) as tmp:
        work = Path(tmp)/"verified"
        work.mkdir()
        (work/"index.json").write_bytes(m20.encode({"release_id": identity, **data}))
        if (work/"index.json").read_bytes()!=index_path.read_bytes():
            raise ValueError("Index changed during staging")
        for item in data["packages"]:
            name = expected.pop((item["product"], item["platform"]))
            if item["filename"] != name or item["external_distribution"] is not False:
                raise ValueError(name)
            shutil.copyfile(source/name, work/name)
            m20_archive.verify(work/name, item)
        (work/"README.txt").write_text(
            f"B3D M20 本機預覽版 {identity}\n\n"
            "Windows x64 請完整解壓 player ZIP，開啟 b3d-player.exe。F5 存檔，F9 讀取。\n"
            "Linux x64 使用 tar -xzf 解開 player 包，進入該目錄後執行 ./b3d-player。\n"
            "Linux 需要 SDL2 和 OpenSSL 3。Vulkan 版需要 libvulkan.so.1 及相容驅動。\n"
            "Linux 編輯器另需 Python 3 與 Tk。含光照模組時需 GdkPixbuf 2、GObject 和 GLib 2。\n"
            "WSL 存檔請放在 Linux 家目錄。材質烘焙需另接 Blender，玩家不需要 Blender。\n"
            "server、sdk、editor 各自獨立解壓。操作和進度轉換請見各包 QUICKSTART.txt。\n"
            "未對外發行或簽核。SHA256SUMS 用於核對檔案內容。\n", encoding="utf8")
        lines = [m20.file_digest(f)+"  "+f.name+"\n" for f in sorted(work.iterdir())]
        (work/"SHA256SUMS").write_text("".join(lines), encoding="ascii", newline="\n")
        work.rename(final)
    return final


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", type=Path)
    parser.add_argument("--destination", type=Path, default=ROOT/"dist")
    args = parser.parse_args()
    print(stage(args.packages.resolve(), args.destination.resolve()))
