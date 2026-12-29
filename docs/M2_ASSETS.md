# P08　兩座城市共用外牆材質

M2 支援場景間共用已登錄的外牆材質，並以建築的永久 ID 綁定。每次套用都另存 Blender 原生檔和 PNG。原始世界定義、生成的建築身分及人工指定的底層外牆不會被取代。只要讀取同一工作空間，其他 CLI 和 Blender 工作階段都能在新版本中看到相同的綁定。

## 從示範副本開始

準備已完成 [M1 示範](QUICKSTART.md) 的工作空間。在專案根目錄的 PowerShell 執行以下命令，以新的資料夾進行示範。攜出和匯入都需要尚未存在的目的地。

```powershell
$lab = Join-Path $env:TEMP ("b3d-" + [guid]::NewGuid().ToString("N"))
$ws = Join-Path $lab edit
$source = Join-Path $lab baseline
.\b3d.cmd workspace export --workspace .\demo\workspace --path $source --json
.\b3d.cmd workspace import --workspace $ws --path $source --json
.\b3d.cmd asset create lake --color '#35baa0' --workspace $ws --json
.\b3d.cmd asset link lake --object-id coast/west/homes/lot-01 --workspace $ws --json
.\b3d.cmd asset link lake --object-id city/west/homes/lot-02 --workspace $ws --json
.\b3d.cmd asset link lake --object-id city/west/homes/lot-03 --mode tracking --workspace $ws --json
.\b3d.cmd asset override lake --object-id city/west/homes/lot-02 --color '#fac022' --workspace $ws --json
.\b3d.cmd asset update lake --color '#d26180' --workspace $ws --json
.\b3d.cmd asset inspect lake --workspace $ws --json
.\b3d.cmd asset sync lake --object-id city/west/homes/lot-03 --workspace $ws --json
.\b3d.cmd inspect --target city --workspace $ws --json
```

完成後，coast 第一棟仍是原始湖水綠，city 第二棟為局部覆寫的黃色，第三棟透過追蹤更新變為粉紅。每次變更可從回覆的 `result.artifacts.blend` 和 `result.artifacts.preview` 取得新的原生檔和預覽。若需準確控制顏色，傳入六位數 sRGB 值。渲染畫面會受照明及色彩管理影響。

## 操作語意

| 操作 | 行為 |
|---|---|
| `asset list`、`asset inspect ID` | 前者列出目前資產，後者包含可用的版本、場景的反向引用、有效顏色、局部覆寫、缺件與待同步狀態 |
| `asset create`、`asset update` | 以新版本保存顏色，更新登錄庫後既有產物保持不變。使用 `--base-revision` 可要求分支頭仍為查詢時版本 |
| `asset link` | 預設固定目前版本。可用 `--version` 指定舊版，以 `--mode tracking` 訂閱更新。已綁定時須先明確解除 |
| `asset override` | 單一建築的覆寫優先於引用色。使用 `--color inherit` 清除覆寫，恢復該引用已鎖定的顏色 |
| `asset sync` | 僅更新指定追蹤引用，保留局部覆寫。來源更新後，未同步前仍使用原版本，查詢時顯示 `pending=true` |
| `asset unlink` | 移除指定建築的引用與局部覆寫，恢復建築原先的外牆 |

綁定、覆寫、同步和解除均先在新的產物目錄產生候選，最後於同一筆交易更新引用與世界版本。Blender 工作期間不持有資料庫寫入鎖。若同一世界的版本已改變則拒絕提交。其他世界不受影響。建置計畫鎖定現有引用，目標房屋消失或連結已變動時須先解決衝突。若已有 GUI 人工外牆編輯，須先處理該編輯再綁定。

## 搬移與缺件

```powershell
$archive = Join-Path $lab archive
$restored = Join-Path $lab restored
.\b3d.cmd workspace export --workspace $ws --path $archive --json
.\b3d.cmd workspace import --workspace $restored --path $archive --json
.\b3d.cmd asset inspect lake --workspace $restored --json
```

目錄中的 manifest.json 提供版本與摘要，workspace.json 記錄白名單內的資料列。assets 與 artifacts 以內容摘要儲存素材與原生產物。匯入只使用本機資料表結構，先驗證摘要及相對路徑，將索引內的原生檔位置重定位，再發布新目錄。攜出包含版本歷史、計畫、綁定和已保存的協作資料。運行中任務、GUI 工作階段、未提交變動和引擎執行檔不會隨封裝搬移。

摘要不符會拒絕整個匯入。缺少素材檔時，回覆中的 `missing` 與 `affected_worlds` 說明影響範圍。受影響的世界可以檢查既有資料，但重新規劃或提交會收到 `MISSING_DEPENDENCY`。請從完整封裝匯入另一個目錄。未受影響的世界仍可使用。

## 驗收與限制

以 `python scripts/assets_demo.py` 執行 A13，預設讀取 demo/workspace 並在 demo/m2/assets 下保存副本與檢查報告。測試涵蓋跨世界固定引用、局部覆寫、追蹤同步、完整還原、原生檔實際顏色、變更日照後重建，以及缺少其中一版材質時的範圍。重跑會建立新目錄。

本階段只支援 M1 建築物的外牆顏色，每次操作一個引用。任意網格、貼圖、著色節點及跨機引擎安裝均不屬於這項實作。共享的是資產版本與來源資料，輸出的不同 Blender 檔案各自包含材質，可獨立開啟。
