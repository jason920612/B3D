# 讓 AI 查詢本機遊戲 CLI

一次取得玩家、客戶端、專服、SDK、編輯器與創作 CLI 的實際回覆。查詢不需模型服務、Blender、圖形介面或既有工作空間。

## 直接查詢已解壓的 Inlet

在本機 `dist/B3D-Inlet-c2404663/`，`catalog.pyz` 與 `player/`、`server/`、`sdk/`、`editor/` 並列。這是另附的工具，未改寫已封存的離線 ZIP。攜出時複製工具和目標平台的產品目錄，保留隱藏檔。工具內含 Inlet 索引及固定摘要。執行只需可信的 Python 3.11 以上及該產品原有的執行環境，無須 Git、原始工作樹或另裝 Python 套件。

先從可信交付紀錄確認 `catalog.pyz` 的 SHA-256，再執行。這份工具共 338,792 位元組，摘要為 `ebedab7fb089ca5d243fe2e674df001e34c6ccf3281a2b4fa5db07c50b566da9`。工具預設從自身所在目錄尋找產品，不受終端目前目錄影響。若兩者分開放，請加 `--root` 指向四個子目錄的上一層。

Windows PowerShell

```powershell
if ((Get-FileHash ./catalog.pyz -Algorithm SHA256).Hash -ne 'ebedab7fb089ca5d243fe2e674df001e34c6ccf3281a2b4fa5db07c50b566da9') { throw 'catalog digest' }
python -I -S catalog.pyz --compact
python -I -S catalog.pyz --operation game.asset.compile
```

Linux Bash

```bash
printf '%s  catalog.pyz\n' ebedab7fb089ca5d243fe2e674df001e34c6ccf3281a2b4fa5db07c50b566da9 | sha256sum --check - || exit 1
python3 -I -S catalog.pyz --compact
python3 -I -S catalog.pyz --operation game.asset.compile
```

若只複製玩家包，用 `--role player --role client` 取得遊戲與網路客戶端契約。若只有編輯器，用 `--role editor --role authoring --compact` 取得面板和創作 CLI 的名稱。

### 重建可攜工具

開發者可在具有提交 `33d27879662b2ccf22e2a02637d06da8243c7574` 的 Git 工作樹根目錄執行[建置腳本](../../scripts/m20_catalog_kit.py)。它從該提交讀取目錄程式及其 Python 相依，使用下節同一份 Inlet 索引。預設輸出至既有的 `dist/B3D-Inlet-c2404663/`，建立模式會拒絕覆寫檔案。可用 `--destination` 指定其他路徑。已有工具時直接執行第二行，重建到記憶體逐位元組比對。

```powershell
python -I -S scripts/m20_catalog_kit.py
python -I -S scripts/m20_catalog_kit.py --verify
```

Windows Python 3.11.9 與 WSL2 Ubuntu Python 3.14.4 各自重建後都與原檔一致。兩端另將工具與四個解壓產品複製到工作樹外的私人暫存目錄，從另一個目錄啟動。精簡名稱、`game.asset.compile` 規格和兩個網路角色的完整回覆逐項吻合原腳本。在副本置換內嵌索引或添加清單外的編輯器檔案，兩端均拒絕執行查詢。

## 從原始工作樹查詢

在專案根目錄以 Python 3.11 以上執行[目錄工具](../../scripts/m20_catalog.py)。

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
