"""Bundle the verified local preview and host checks for offline transfer."""
import argparse
from hashlib import sha256
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]


def host_guide(data, rid, index_sha):
    # Only adapt the example commands. Historical measurements retain their original ID.
    examples, marker, history = data.partition("## 本機實測".encode())
    if not marker:
        raise ValueError("Missing boundary between commands and historical measurements")
    examples = re.sub(rb"(?m)(^\$?sha\s*=\s*'?)[0-9a-f]{64}",
                      lambda match: match[1]+index_sha.encode("ascii"), examples)
    examples = re.sub(rb"B3D-M20-preview-[0-9a-f]{8}",
                      b"B3D-M20-preview-"+rid[:8].encode("ascii"), examples)
    examples = re.sub("範例使用本機預覽版 `[0-9a-f]{8}`".encode(),
                      f"範例使用本機預覽版 `{rid[:8]}`".encode(), examples)
    if examples.count(index_sha.encode("ascii")) < 2 or examples.count(rid[:8].encode("ascii")) < 3:
        raise ValueError("Missing Windows or Linux package example")
    return examples+marker+history


def machine_guide(rid, pin):
    return f"""# 離線環境量測

本機預覽版 `{rid}`。先確認外層離線 ZIP 與獨立取得的可信摘要相符。
若要驗收產品，在預定安裝磁碟解開外層 ZIP，從包含 scripts 與 dist 的根目錄執行。
不需 Python、管理員權限或網路。只記錄環境，不安裝或啟動產品。
下例用於兩平台共用一台開發機。若是在獨立主機執行，請略去最後的共用主機參數。

## Windows PowerShell

```powershell
./scripts/m20_machine.ps1 -OutputFile ./windows-x64.json -Index ./dist/B3D-M20-preview-{rid[:8]}/index.json -TrustedIndexSha256 {pin} -SharedHost
```

## Linux Bash

```bash
bash scripts/m20_machine.sh "$HOME/linux-x64.json" dist/B3D-M20-preview-{rid[:8]}/index.json {pin} --shared-host
```

請保留輸出的摘要與原始 JSON，避免文字工具改寫換行。再次測試請指定新的輸出檔名。
接著依 [主機驗收](M20_HOST.md) 執行產品。量測環境無法證明乾淨安裝或硬體渲染。
""".encode("utf8")


def pack(preview, dest, summary_path=ROOT/"docs/game/M20_PREVIEW.json", guide=None, machine=False,
         editor_guide=None):
    summary_data = summary_path.read_bytes()
    summary = json.loads(summary_data)
    rid = summary["release_id"]
    if not re.fullmatch("[0-9a-f]{64}", rid) or summary["external_distribution"] is not False:
        raise ValueError("Expected a local preview summary")
    name = "B3D-M20-preview-" + rid[:8]
    source = preview / name
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / ("B3D-M20-offline-" + rid[:8] + ".zip")
    if target.exists():
        raise FileExistsError(target)
    expected = dict(summary["artifacts"])
    expected["index.json"] = summary["evidence_sha256"]["packages/index.json"]
    index = json.loads((source/"index.json").read_bytes())
    if (index["release_id"] != rid or index["external_distribution"] is not False or
            len(index["packages"]) != 8 or len(expected) != 9 or
            {p["filename"]:p["artifact_id"] for p in index["packages"]} != summary["artifacts"]):
        raise ValueError("local preview mismatch")
    with TemporaryDirectory(dir=dest) as tmp:
        draft = Path(tmp) / target.name
        digests = []
        with ZipFile(draft, "x") as archive:
            def add(path, data):
                archive.writestr(ZipInfo(path), data, compress_type=ZIP_DEFLATED)
                digests.append(sha256(data).hexdigest() + "  " + path + "\n")

            for file, digest in sorted(expected.items()):
                if Path(file).name != file or "/" in file or "\\" in file:
                    raise ValueError(file)
                data = (source/file).read_bytes()
                if sha256(data).hexdigest() != digest:
                    raise ValueError(file)
                add(f"dist/{name}/{file}", data)
            extra = b""
            if guide is not None:
                guide_text = guide.read_text(encoding="utf8")
                if rid not in guide_text:
                    raise ValueError("Quick start must identify the exact local release")
                add("PLAY.md", guide_text.encode("utf8"))
                extra = "先看 PLAY.md，內含本版的鍵盤操作與自動試玩命令。\n".encode()
            if editor_guide is not None:
                if __package__:
                    from .m20_verify_offline import editor_example
                else:
                    from m20_verify_offline import editor_example
                editor_data = editor_guide.read_bytes()
                text = editor_data.decode("utf8")
                editors = [p["filename"] for p in index["packages"] if p["product"] == "editor"]
                if len(editors) != 2 or rid not in text or not all(f in text for f in editors):
                    raise ValueError("Editor guide must identify the release and both editor packages")
                add("EDITOR.md", editor_data)
                example = editor_example(text)
                if example is not None:
                    add("two_worlds.py", example)
                extra += "使用 CLI 同時編譯不同世界，請看 EDITOR.md。\n".encode()
            if machine:
                add("docs/game/M20_MACHINE.md", machine_guide(rid, expected["index.json"]))
                add("scripts/m20_machine.ps1", (ROOT/"scripts/m20_machine.ps1").read_bytes())
                add("scripts/m20_machine.sh", (ROOT/"scripts/m20_machine.sh").read_bytes().replace(b"\r\n", b"\n"))
                extra += "選用的離線環境量測請見 docs/game/M20_MACHINE.md。\n".encode()
            add("README.txt", extra + f"解壓後到 dist/{name}/ 選擇平台與產品，再完整解壓該產品。\n".encode() +
                (source/"README.txt").read_bytes() +
                "\n主機驗收選用工具和步驟見 docs/game/M20_HOST.md。\n".encode())
            for file in ("scripts/m20_host.ps1", "scripts/m20_host.sh", "scripts/m20_host_json.awk",
                         "docs/game/M20_HOST.md", "docs/game/M20_PREVIEW.json"):
                data = summary_data if file.endswith(".json") else (ROOT/file).read_bytes()
                if file.endswith(".md"):
                    data = host_guide(data, rid, expected["index.json"])
                    data = re.sub(rb"\[([^\]]+)\]\((M20[_A-Z]*\.md)\)", rb"\1 (docs/game/\2)", data)
                if file.endswith((".sh", ".awk")):
                    data = data.replace(b"\r\n", b"\n")
                add(file, data)
            add("SHA256SUMS", "".join(digests).encode("ascii"))
        with ZipFile(draft) as check:
            if check.testzip() is not None:
                raise ValueError("bad ZIP")
        draft.rename(target)
    print(sha256(target.read_bytes()).hexdigest(), target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT/"dist")
    parser.add_argument("--destination", type=Path, default=ROOT/"dist")
    parser.add_argument("--summary", type=Path, default=ROOT/"docs/game/M20_PREVIEW.json")
    parser.add_argument("--guide", type=Path, help="Optional release-specific Markdown guide")
    parser.add_argument("--editor-guide", type=Path, help="Optional offline editor CLI walkthrough")
    parser.add_argument("--machine", action="store_true", help="Include offline Windows and Linux machine inventory tools")
    args = parser.parse_args()
    pack(args.source, args.destination, args.summary, args.guide, args.machine, args.editor_guide)
