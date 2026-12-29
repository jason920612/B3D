# M2 · Blender 視窗與 CLI 共同編輯

## 在一座已發布的城市上協作

先依[快速開始](QUICKSTART.md)建置本機城市。下例假設工作空間位於 `E:\BLENDER\my-city`。請把路徑換成自己的工作空間。每個終端都在專案根目錄執行並設定相同的 `$scene`。工作階段的操作者名稱用於追溯，權限取決於本機帳戶。

```powershell
$scene = @('--workspace', 'E:\BLENDER\my-city', '--scene', 'city_main', '--json')
$state = (.\b3d.cmd collab status @scene | ConvertFrom-Json).result
$state.fields
.\b3d.cmd collab open @scene --actor designer
```

`open` 另開 Blender 工作階段，使用新目錄中的原生檔副本。可重複開啟並分配不同的操作者標籤。使用相機的「正交比例」調整構圖，或在物件模式調整房屋 Z 軸倍率。CLI 讀取 `collab status` 後可看見已提交結果及近期工作階段狀態。

下例的兩個操作者從同一版本出發，分別修改房屋高度及牆色。每行可以在不同終端執行，使用同一個 `$base`。

```powershell
$base = $state.revision
$house = 'city/west/homes/lot-02'
.\b3d.cmd collab edit @scene --actor modeler --base-revision $base --object $house --field scale --value 1.25
.\b3d.cmd collab edit @scene --actor painter --base-revision $base --object $house --field facade --value '#33A966'
```

| 物件 | 欄位 | 意義 |
|---|---|---|
| 建築永久 ID | scale | 相對原始房屋的 Z 軸倍率 |
| 建築永久 ID | facade | 第一材質槽的純色外牆，可用 blue、brick 或十六進位色碼。已綁定資產的外牆須改用 asset override |
| camera | ortho_scale | 相對場景原始正交比例的倍率。數值越大，取景越廣 |

倍率允許 0.001 至 1000。Blender 會依自身屬性範圍限制數值，無法套用時工作階段回報錯誤。直接改動共用材質會影響所有引用它的物件，僅改一棟時請為該棟分離材質。其他幾何、節點、集合等未追蹤的編輯只留在本機 GUI，請另存保留。

## 處理同欄位衝突、局部撤回及匯出

若兩個操作者從同一版提交不同外牆色，後者收到 `REVISION_CONFLICT`。讀取原值、目前值及提議值後，依 `conflict_id` 選擇 `current` 保留目前值或 `proposed` 採用提議。以下示範已確認只有一筆待解衝突的情形。

```powershell
$state = (.\b3d.cmd collab status @scene | ConvertFrom-Json).result
$state.conflicts | Format-List
if ($state.conflicts.Count -eq 1) {
    $id = $state.conflicts[0].conflict_id
    $edit = (.\b3d.cmd collab resolve @scene --actor lead --conflict-id $id --choice proposed | ConvertFrom-Json).result
    if ($edit.edit_id) {
        .\b3d.cmd collab undo @scene --actor lead --edit-id $edit.edit_id
    }
}
.\b3d.cmd collab export @scene
```

`undo` 追加一筆只還原該欄位的變更。其他欄位和相機仍保留。若該欄位又被修改，會保留衝突並要求重新決定。每次 `export` 將當前提交快照套用至建置原件，另存全新的 `blend` 及 `preview`，回傳場景、來源世界版本與工作空間版本。一般 `world list` 的產物仍指向建置版本，取得含協作修改的場景請用 `collab export`。

若只要查看已提交的協作畫面，執行 `.\b3d.cmd view capture @scene --angle top`。有生效覆寫時，透視、俯視與正視均使用合併後的場景，回傳 `layer=collaboration`、建置來源 `source_revision` 與拍攝快照 `revision`。拍攝與匯出都會拒絕尚有衝突的場景。

## 同步與復原

- 協作日誌存入工作空間。每個 GUI 使用 `.b3d/sessions` 內的獨立副本。已提交欄位可從新的工作階段重播；未提交的本機編輯需自行保留副本。
- 橋接透過 Blender 主執行緒計時器約每 0.25 秒同步。變換操作、介面鎖定或非物件模式可能暫停，狀態為 `busy`。若本機候選尚未決議，暫停覆寫該欄位。燈光等修改在另一世界提交時，既有場景仍可工作。
- 當同一世界重建後，已開啟的工作階段會顯示 `stale`。請保留本地未提交內容並重新開啟協作。失去覆寫目標、外牆出現不相容的新綁定或有未解決衝突時，建置不得直接發布。可先撤回對應編輯或解決衝突。
- `collab status` 的 `sessions` 列出最近 15 秒有心跳的視窗，並非作業系統程序清單。若出現 `failed`，查看傳回的錯誤與工作階段目錄的 `blender.log`。手動關閉工作視窗即可停止同步。直接開啟 .blend 不會自動啟動橋接。

## A04 驗收方式

Windows 執行 `python scripts/collab_demo.py`。腳本在獨立桌面建立真實 Blender GUI，用計時器操作相機，兩個 CLI 程序分別提交建築高度和外牆。再製造同欄位衝突、解決及撤回，最後另開背景 Blender 讀回匯出結果。此測試以程式模擬 GUI 操作，不包含人工滑鼠與鍵盤驗收。結果保存至 `demo/m2/collab` 的新執行目錄。
