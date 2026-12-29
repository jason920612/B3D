"""將已在雙平台驗收的 M19 本機研究來源與使用工具另行交付。"""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import zipfile


def digest(data):
    return sha256(data).hexdigest()


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def guide(info, hashes):
    return f"""# B3D 本機研究來源套件

版本 `{info["release_id"]}`，僅供本機，禁止以本套件作為公開散布授權。

先從可信交付紀錄核對外層 ZIP 的 SHA-256，核對後解壓至新的空白工作目錄。將同版 `index.json` 與本機平台對應的原封編輯器放在旁邊的 `packages` 子目錄。無需其他遊戲包、SDK、Git、專案原始樹或網路。Windows 可直接使用該編輯器內附 Python。Linux 需已有 Python 3.11 以上。

```text
authoring/README.md
authoring/M19_AUTHORING.md
authoring/receipt.json
authoring/m19_authoring.py
authoring/check_m19_authoring.py
authoring/source.zip
packages/index.json
packages/b3d-editor-windows-x64.zip   (Windows)
packages/b3d-editor-linux-x64.tar.gz  (Linux)
```

在上述目錄的上一層執行，也就是能同時看到 `authoring` 與 `packages` 的路徑。新建 `app` 會保留編輯器全部原檔並增加 {len(info["files"])} 份研究輸入。若目的地已存在，請選其他新路徑。

## Windows PowerShell

```powershell
$ErrorActionPreference = 'Stop'
$editor = 'packages/b3d-editor-windows-x64.zip'
if ((Get-FileHash $editor).Hash -ne '{info["editors"]["windows-x64"]}') {{ throw 'editor mismatch' }}
if ((Get-FileHash 'authoring/m19_authoring.py').Hash -ne '{hashes["m19_authoring.py"]}') {{ throw 'tool mismatch' }}
New-Item -ItemType Directory -Path bootstrap -ErrorAction Stop | Out-Null
Expand-Archive -LiteralPath $editor -DestinationPath bootstrap
$inputs = @('--index', 'packages/index.json', '--index-sha256', '{info["index_sha256"]}',
            '--bundle', 'authoring/source.zip', '--bundle-sha256', '{hashes["source.zip"]}')
& ./bootstrap/python/python.exe -I -B authoring/m19_authoring.py assemble @inputs --platform windows-x64 --destination app
if ($LASTEXITCODE) {{ throw 'assembly failed' }}
Push-Location app
try {{
    & ./python/python.exe -B -s -E -X utf8 -m b3d schema game research source --json
    & ./python/python.exe -B -s -E -X utf8 -m b3d workspace init lab --path ../ws --json
}} finally {{
    Pop-Location
}}
```

## Linux Bash

```bash
set -eu
printf '%s  %s\\n' '{hashes["m19_authoring.py"]}' authoring/m19_authoring.py | sha256sum -c -
python3 -I -B authoring/m19_authoring.py assemble --platform linux-x64 --destination app \\
    --index packages/index.json --index-sha256 '{info["index_sha256"]}' \\
    --bundle authoring/source.zip --bundle-sha256 '{hashes["source.zip"]}'
(cd app && python3 -B -s -E -X utf8 -m b3d schema game research source --json)
(cd app && python3 -B -s -E -X utf8 -m b3d workspace init lab --path ../ws --json)
```

## 下一步

[操作與編譯說明](M19_AUTHORING.md#使用-cli-修改及編譯) 內有來源查詢範例、各操作的輸入輸出和兩階段檢查方法。Windows 若沒有另外安裝 Python，從工作目錄使用 `./bootstrap/python/python.exe` 代替 `python`。可在 `receipt.json` 的 `files` 取得驗收工具的摘要。

組裝不會執行研究來源。編譯另需本機 C++ 工具鏈及對特定候選摘要的明確許可。請勿直接把計畫回傳值自動設為信任值。新版本需使用配套的新索引、編輯器和來源包。

`receipt.json` 保存交付檔案摘要與兩平台記憶體核心建置結果。來源 ZIP 內的 `source.json` 保存每項研究輸入的 SHA-256。執行本機研究不會改寫原封產品。
""".encode()


def deliver(folder, out, reports):
    require(set(reports) == {"windows-x64", "linux-x64"}, "Both platform reports are required")
    files = {name: (folder / name).read_bytes() for name in
             ("source.zip", "m19_authoring.py", "check_m19_authoring.py", "M19_AUTHORING.md")}
    guide_text = files["M19_AUTHORING.md"].decode("utf8").split("## 由發行端製作")[0]
    files["M19_AUTHORING.md"] = guide_text.replace("[SDK](M20_SDK.md)", "SDK").encode()
    hashes = {k: digest(v) for k, v in files.items()}
    with zipfile.ZipFile(io.BytesIO(files["source.zip"])) as bundle:
        info = json.loads(bundle.read("source.json"))
        require(info["external_distribution"] is False and re.fullmatch("[0-9a-f]{64}", info["release_id"]),
                "Unexpected source release")
        for name, h in info["files"].items():
            require(digest(bundle.read("source/" + name)) == h, f"Bad source {name}")
    verified = {}
    for platform, report in reports.items():
        r = json.loads(report.read_bytes())
        a = r["assembly"]
        require(r["bundle_sha256"] == hashes["source.zip"] and r["index_sha256"] == info["index_sha256"]
                and r["assembly_tool_sha256"] == hashes["m19_authoring.py"]
                and r["check_tool_sha256"] == hashes["check_m19_authoring.py"]
                and r["modules"] == ["memory"] and a["platform"] == platform
                and a["release_id"] == info["release_id"] and a["snapshot_sha256"] == info["snapshot_sha256"]
                and a["editor_sha256"] == info["editors"][platform] and r["compiled"] is True
                and r["original_unchanged"] is True and r["checked_builds"] == 2
                and r["unauthorized"] == "CAPABILITY_UNAVAILABLE" and r["baseline"] != r["candidate"],
                f"Missing verification {platform}")
        verified[platform] = {k: r[k] for k in ("baseline", "candidate", "source_digest",
                                                "candidate_source_digest", "unauthorized", "original_unchanged")}
    files["README.md"] = guide(info, hashes)
    hashes["README.md"] = digest(files["README.md"])
    receipt = dict(format="b3d.research.delivery.1", release_id=info["release_id"], external_distribution=False,
                   snapshot_sha256=info["snapshot_sha256"], index_sha256=info["index_sha256"],
                   editors=info["editors"], files=hashes, memory=verified)
    files["receipt.json"] = (json.dumps(receipt, sort_keys=True, indent=2) + "\n").encode()
    output = out / f'B3D-M19-authoring-{info["release_id"][:8]}.zip'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for key, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo("authoring/" + key), data, zipfile.ZIP_DEFLATED)
    with output.open("xb") as stream:
        stream.write(buf.getvalue())
    return dict(file=output.name, sha256=digest(buf.getvalue()), external_distribution=False,
                files={k: digest(v) for k, v in files.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("folder", "out", "windows", "linux"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(deliver(args.folder, args.out, {"windows-x64": args.windows, "linux-x64": args.linux})))
