# 讓 AI 查詢本機遊戲 CLI

在專案根目錄以 Python 3.11 以上執行[目錄工具](../../scripts/m20_catalog.py)。一次取得玩家、客戶端、專服、SDK、編輯器與創作 CLI 的實際回覆。查詢不需模型服務、Blender、圖形介面或既有工作空間。

## 先查名稱，再取參數

準備同一版、同一平台的解壓目錄。下方 `--root` 的直接子目錄為 `player/`、`server/`、`sdk/`、`editor/`，每個子目錄都含 `manifest.json`。保留隱藏的 `.runtime/`。若只查一項，可只解開該產品。另從可信交付紀錄核對 `index.json` 的 SHA-256。以下以 [Inlet](DELIVERY.md) 為例，路徑可依解壓位置更換。

Windows PowerShell

```powershell
$catalog = @(
    '-I', '-B', 'scripts/m20_catalog.py',
    '--root', 'dist/B3D-Inlet-c2404663',
    '--index', 'dist/B3D-M20-preview-c2404663/index.json',
    '--index-sha256', '4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60'
)
python @catalog --compact
python @catalog --role client --role server
python @catalog --operation game.asset.compile
```

Linux Bash

```bash
catalog=(
  -I -B scripts/m20_catalog.py
  --root '.runtime/m20/inlet/離線 測試/linux-x64'
  --index dist/B3D-M20-preview-c2404663/index.json
  --index-sha256 4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60
)
python3 "${catalog[@]}" --compact
python3 "${catalog[@]}" --role client --role server
python3 "${catalog[@]}" --operation game.asset.compile
```

第一行查詢只列名稱、發現命令和核對資訊。第二行比較客戶端與專服的完整命令契約。第三行只調用編輯器內的創作 CLI 查詢該操作的型別、用法與回報欄位，無須先執行編譯。若要實際編譯多個世界，請看[雙世界範例](INLET_CLI.md)。

## 讀取結果

不加篩選時取得全部回覆。成功時 `success=true`，`result.roles` 依角色分組。一般輸出每個查詢均有 `cwd`、`argv` 和原始 JSON `response`。例如 `result.roles.player.worlds` 可讀到預設世界及各世界修訂。`--compact` 將相同工作目錄合併，`argv` 以查詢名稱為鍵，省略大型回覆。`--operation` 只接受創作 CLI 的單一操作名稱。

| 角色 | 產品目錄 | 可讀取的回覆 |
| --- | --- | --- |
| `player` | `player` | `capabilities`、`schema`、`worlds` |
| `client` | `player` | `b3d-client` 的 `capabilities`、`schema` |
| `server` | `server` | 專服的 `capabilities`、`schema` |
| `sdk` | `sdk` | 編譯工具的 `capabilities`、`schema` |
| `editor` | `editor` | 面板與動作的 `capabilities`、`schema` |
| `authoring` | `editor` | `python -m b3d` 的 `capabilities`，指定操作時改查 `schema` |

重用命令時，先進入 `--root` 下的 `cwd`，將 `argv` 作為參數陣列傳入，不拼成 shell 字串。Windows 子程序若只設定 `cwd`，請先將 `./` 開頭的程式路徑依這個目錄轉為絕對路徑。以 `result.environment` 指定的 `B3D_BLENDER=.` 限制本次探測，避免搜尋或啟動機器上的 Blender。Linux 編輯器用系統 Python 3.11 以上。完整回覆可能包含本機路徑，公開分享時請選用精簡輸出。

目錄只做探索。`registered` 表示有登錄，`reported_available` 和 `reported_unavailable` 是創作 CLI 在當次無頭環境的自述。實際操作仍受工作空間、授權、設備及工具鏈限制。其他角色不從登錄名稱推斷可用性。

## 信任範圍與驗收

使用自己控制、查詢期間無其他人寫入的本機目錄與已核准的程式。工具先核對外部指定的索引摘要、發行身分、八包矩陣，再依索引檢查所有選定產品的清單與逐檔內容。多餘檔案、連結、遺失或變動的檔案都會阻止查詢。未選產品不執行、不驗檔。檔案核對或子程序失敗時回傳非零狀態與 `success=false`。工具不下載、更新、開服、試玩或簽署。

Windows x64 與同機 WSL2 Ubuntu x64 的 Inlet 解壓目錄分別核對 2,280 和 295 份檔案，包含各自四份清單。完整與精簡回覆的名稱逐項相同。兩端都有 `coast`、`gate`、`lamp`，客戶端與專服分別登錄 7、17 個操作，編輯器有 127 個動作，創作 CLI 回報 231 項，其中 189 項自述可用。兩端都成功取得 `game.asset.compile` 的規格。本次沒有執行這 231 項操作。

可用 `python -B -m unittest discover -s tests -p test_m20_catalog.py` 重驗[合成資料案例](../../tests/test_m20_catalog.py)，涵蓋索引或清單改變、第二個產品損壞時零啟動、多餘檔案、缺少客戶端與查詢篩選。
