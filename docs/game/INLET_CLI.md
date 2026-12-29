# Inlet 離線編輯器　用 CLI 同時編譯兩個世界

把本頁交給能執行本機命令的 AI，或自行執行下方程式。一次請求會為兩個世界各自編譯一份不同的靜態資產。程式再用原生載入器逐一核對清單和資料塊，最後印出可供下個終端接手的 JSON。

| 世界 | 來源資產 ID | 編輯器隨附範例 |
|---|---|---|
| `quay-light` | `lamp-model` | `game/editor/street_lamp.gltf` |
| `hill-entry` | `door-model` | `game/editor/tower_door.gltf` |

這兩個檔案只展示模型。編譯後不會自動接上燈塔遊戲的照明、門鎖、碰撞和任務規則。整個流程離線執行，不需 Blender、模型服務、編譯器或 Git 工作樹。

本頁適用於本機預覽版 `c24046637c2ae33eb7b86cd5ce55851536e23fe595943c786764d65eb330d41e`。

## 先準備檔案

先將外層離線 ZIP 完整解開，再從同時放有 `EDITOR.md`、`two_worlds.py` 和 `dist/` 的根目錄執行下面一組命令。腳本已隨包提供，無須另存。以下命令會在根目錄下新建 `editor/`，完整解開對應平台的編輯器，再從該目錄執行上一層的 `two_worlds.py`。請保留隱藏的 `.runtime/`，其中有原生載入器。

Windows x64 在 PowerShell 執行。Python 隨編輯器提供，請選用較短的解壓路徑。

```powershell
$ErrorActionPreference = 'Stop'
New-Item -ItemType Directory -Path .\editor | Out-Null
Expand-Archive -LiteralPath .\dist\B3D-M20-preview-c2404663\b3d-editor-windows-x64.zip -DestinationPath .\editor
Set-Location .\editor
.\python\python.exe -B -E -s -X utf8 ..\two_worlds.py
```

Linux x64 需有系統 Python 3.11 以上及 OpenSSL 3。請使用原生可寫檔案系統，在 Bash 執行。

```bash
set -e
umask 077
mkdir editor
tar -xzf dist/B3D-M20-preview-c2404663/b3d-editor-linux-x64.tar.gz -C editor
cd editor
python3 -B -E -s -X utf8 ../two_worlds.py
```

再次執行時留在 `editor/`，只重跑對應區塊的最後一行。每次都會建立新的私人工作空間，不覆寫範例或舊結果。若只收到 Markdown 與對應的編輯器包，可將下方唯一的 Python 區塊存成 UTF-8 的 `two_worlds.py`，自行將編輯器解開到同層的 `editor/` 中，再從該目錄執行最後一行。

## two_worlds.py

```python
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from uuid import uuid4

editor = Path.cwd()
examples = {
    "quay-light": ("lamp-model", "street_lamp.gltf"),
    "hill-entry": ("door-model", "tower_door.gltf"),
}
workspace = Path(tempfile.mkdtemp(prefix="est-")).resolve()
print("workspace =", workspace, file=sys.stderr)


def cli(*args, packet=None):
    cmd = [sys.executable, "-B", "-E", "-s", "-X", "utf8", "-m", "b3d", *args, "--json"]
    data = None if packet is None else json.dumps(packet).encode()
    proc = subprocess.run(cmd, cwd=editor, input=data, capture_output=True, timeout=180)
    if not proc.stdout:
        sys.exit(proc.stderr.decode("utf8", errors="replace") or "CLI produced no JSON")
    reply = json.loads(proc.stdout)
    if proc.returncode or not reply.get("success"):
        sys.exit(json.dumps(reply, ensure_ascii=False))
    return reply["result"]


def asset(action, targets, **params):
    options = {"idempotency_key": uuid4().hex} if action in ("import", "compile") else {}
    request = dict(protocol="1.0", operation="game.asset." + action,
                   request_id=uuid4().hex, workspace=str(workspace), branch="main",
                   targets=targets, parameters=params, options=options)
    return cli("execute", "--stdin", packet=request)


def check(ok, message):
    if not ok:
        sys.exit(message)


fields = cli("schema", "game", "asset", "compile")["parameters"]["properties"]
check({"sources_by_world", "workers", "portable"} <= fields.keys(), "Wrong editor version")
cli("workspace", "init", "estuary", "--path", str(workspace))
sources = {}
counts = {}
for world, (name, filename) in examples.items():
    path = editor / "game" / "editor" / filename
    row, = asset("import", [name], format="gltf", path=str(path),
                 portable=True, authorized=True)["items"]
    sources[world] = [dict(asset_id=name, revision=row["revision"])]
    counts[world] = len(row["entities"])

batch = asset("compile", list(examples), sources_by_world=sources, workers=2,
              portable=True, release=True, quality="base")
check(batch["metrics"] == {"workers": 2, "succeeded": 2, "failed": 0}, "Batch incomplete")
check([row["target"] for row in batch["items"]] == list(examples), "Unexpected world order")
worlds = {}
for row in batch["items"]:
    world = row["target"]
    source, = sources[world]
    portable, = row["portable_sources"]
    digest = row["manifest_digest"]
    check(row["published"] and portable["asset_id"] == source["asset_id"], world)
    result, = asset("verify", [world], manifest_digest=digest)["items"]
    check(result["verified"] and result["target"] == world
          and result["manifest_digest"] == digest and result["meshes"] > 0
          and result["nodes"] == counts[world], "Native verification failed for " + world)
    record, = asset("inspect", [source["asset_id"]], revision=source["revision"])["items"]
    check(record["references"] == [dict(world_id=world, manifest_digest=digest)],
          "Source mismatch for " + world)
    worlds[world] = dict(local_source=source, portable_source=portable,
                         manifest_digest=digest, nodes=result["nodes"],
                         meshes=result["meshes"], verified=True)
check(len({w["manifest_digest"] for w in worlds.values()}) == 2, "Repeated manifest")
print(json.dumps(dict(workspace=str(workspace), branch="main",
                      metrics=batch["metrics"], worlds=worlds), indent=2))
```

## 核對本版結果

用本版原封編輯器在 Windows 和 WSL2 Ubuntu 分別執行，兩邊都回報 `workers=2`、`succeeded=2`、`failed=0`。兩個世界都須為 `verified=true`。同一世界在兩端的本機修訂不同，可攜來源修訂和清單摘要相同。維持本頁範例及參數不變時，可用下表核對。

| 世界 | 節點數 | 網格數 | manifest_digest |
|---|---:|---:|---|
| `quay-light` | 12 | 12 | `af373f6d01173ea78c98134513666bbbb20f222afdb277f777e3e62e3d1d9c9b` |
| `hill-entry` | 1 | 1 | `56c7b01599098f63e316ec38504a91c8596c74e04aec22a50ee66c7936a52bf3` |

程式沿用工作空間顯示名稱 `estuary`，以便與上一版執行相同的範例。每次執行的目錄都是新的。這裡的清單摘要屬於編輯器範例，不能用來判斷玩家的 `gate` 或 `lamp` 存檔是否相容。

## 交給下一個終端

成功時標準輸出只有一份 JSON。保存它和 `workspace` 指向的目錄，暫存位置可能被系統清理。下次想查同一版時，讀取這份 JSON，重新執行 `game.asset.inspect` 並傳入 `local_source` 中的資產 ID 及本機修訂。呼叫 `game.asset.verify` 則使用世界名稱和該世界的 `manifest_digest`。可攜來源修訂 `portable_source.revision` 供跨工作空間比較，不用來查詢本機創作版本。

`workers=2` 是同時編譯的上限。增加世界時，將每個名稱同時加入 `targets` 與 `sources_by_world`，兩邊的名稱須完全相符。每個世界各自發布，若收到 `PARTIAL`，請查看錯誤詳情的 `items`，只重試失敗項目。這裡的 `authorized=True` 限於範例素材，匯入其他內容前必須先確認使用權。`release=True` 會套用資產發布檢查，未向外部通道發布。

若要另存單一世界的可攜包，在相同工作空間對該世界再執行一次 `game.asset.compile`。只傳一個目標，使用 `sources=[local_source]` 取代 `sources_by_world`，沿用 `portable=True`、`release=True` 和 `quality="base"`，再指定不存在的 `package_path`。請勿讓多個世界共用同一個輸出目錄。
