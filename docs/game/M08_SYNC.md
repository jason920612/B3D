# M8 場景同步與選擇性回寫

編輯目標使用 `game.asset.import` 傳回的 `asset_id`。每個場景與分支各有來源版本、工作副本和同步日誌。從已經匯入的場景讀取最新快照，選取 `fields` 中的永久 ID，不以顯示名稱定位。

```powershell
$ws = '.\island-work'
$scene = 'beacon'
$r = .\b3d.cmd game edit sync $scene --workspace $ws --action pull --json | ConvertFrom-Json
$snapshot = $r.result.items[0]
$lamp = ($snapshot.fields.PSObject.Properties | Where-Object { $_.Value.name -eq 'Beacon_Lamp' }).Name
if (@($lamp).Count -ne 1) { throw '請從 fields 選擇唯一的永久 ID' }
```

## 從提案到提交

以下函式將同一筆協議請求交給 CLI。每次新操作產生不同的冪等鍵。需要重送時，保留原封包、參數、基準和冪等鍵。

```powershell
function Send-SceneEdit($parameters, $revision) {
    $id = [guid]::NewGuid().ToString('N')
    $packet = @{
        protocol = '1.0'
        request_id = $id
        operation = 'game.edit.sync'
        workspace = $ws
        targets = @($scene)
        base_revision = $revision
        parameters = $parameters
        options = @{idempotency_key = $id}
    }
    $response = $packet | ConvertTo-Json -Depth 12 -Compress |
        .\b3d.cmd execute --stdin --json | ConvertFrom-Json
    if (!$response.success) { throw ($response.error | ConvertTo-Json -Depth 20) }
    $response.result.items[0]
}
$proposal = Send-SceneEdit @{
    action = 'propose'
    actor = 'studio'
    changes = @(@{entity_id = $lamp; field = 'position'; value = @(1, 2, 3)})
} $snapshot.revision
$proposal.impact
$commit = Send-SceneEdit @{
    action = 'commit'
    actor = 'studio'
    proposal_id = $proposal.proposal_id
} $proposal.base_revision
$commit.revision
```

提交只切換來源。重新編譯時，同時傳入資產 ID 和回覆的 `revision`。既有編譯包與試玩實例仍固定原版。多目標請求逐項回報，若基準不同，分開送出各自的提案和提交。

| 操作 | 欄位和結果 |
|---|---|
| `game.blender.attach` | 原生場景可指定 `mode` 為 `background` 或 `interactive`。回覆含建置、`connection_id`、`working_copy`、基準、初始欄位與游標。互動模式另開 Blender。 |
| `game.blender.detach` | 指定 `connection_id`。離線後保留副本及提案，另一個終端可省略連線 ID 續交原提案。 |
| `game.edit.sync` | `pull` 回完整快照、來源映射和指定 `cursor` 之後的事件。`propose` 可帶連線及從 1 起算的 `sequence`。序號中斷後重取快照及 `expected_sequence`。`busy=true` 時延後處理。 |
| `game.edit.resolve` | 使用衝突回覆的 `conflict_id` 及 `revision`。後者同時填入外層 `base_revision` 與 `reviewed_revision`。選 `choice=current`、`proposed` 或 `manual`，手動選擇另送恰好涵蓋衝突欄位的 `changes`。取得新提案後再提交。 |
| `game.play.capture` | 以實例 ID 為目標，傳入 `scene_id`、`tick`、`entities` 和 `fields` 陣列。基準須在該世界的固定清單內。回覆的提案須改用場景 ID 交給 `game.edit.sync`。若全部排除，`proposal_id` 為空。 |

## 欄位與衝突

- `matrix` 為 16 個 row-major 局部仿射矩陣元素，`position` 是其局部平移向量，單位為公尺。兩者不可同批重複寫入。`parent` 接受永久 ID 或 null，`visible` 為布林，`delete` 只接受 true。刪除前須先重綁子節點。
- `materials` 指向既有材質 ID。第 0 槽的 `base_color` 採線性 RGBA，值域 0 至 1，寫入實例副本。相機、燈光、元件沿用快照中 `camera`、`light`、`components` 的完整欄位集。節點圖和拓撲更新另匯入完整來源。生成物的寫入留在新副本及 `params.generated_overrides`，不會回寫世界定義。若先後調整局部位置和矩陣，覆寫只保留最後矩陣。
- 兩方改到同一欄位且值不同、刪除對改值、父鏈或對應材質槽變更，均保留候選並回 `REVISION_CONFLICT`。以 `conflicts` 查看三值與來源。已閱版本過期必須重閱。已刪除物件不能只靠改值復活，須另行還原來源。
- 撤銷使用 `action=propose` 和 `undo=<transaction_id>` 取代 `changes`，外層帶目前版本。以回傳的 `base_revision` 提交反向提案。對反向提交再次撤銷可重做。刪除和沒有實際變更的提交不支援欄位撤銷。
- 擷取只讀 M10 最新已提交步。玩家 `p1` 和觀測有提供 `car_position_m` 時的 `car` 採世界座標，掛載與祖先變換先反解為局部座標。其他已編譯實體使用 `game.play.entities` 取回同一步的局部位置，並核對父級。多資產使用 `asset_id::entity_id`。速度、瞬間事件及沒有來源的物件在 `excluded` 逐項回報。內建示範沒有可寫映射，須另行使用已編譯來源。

## M08-A02 重現

測試在新建暫存工作空間匯入來源，結束後移除測試副本。下列三個輸入環境變數分別指定燈塔原生檔、Blender 和含 assets、play 的原生執行檔。未提供相關輸入時會略過對應整合案例。證據目錄須為新位置。

```powershell
$env:B3D_SYNC_BLEND = 'demo/m5/starter/beacon.blend'
$env:B3D_SYNC_BLENDER = (Resolve-Path '.runtime/m5/blender/blender.exe').Path
$env:B3D_SYNC_GAME = (Resolve-Path '.runtime/game/build/b3d-game.exe').Path
$env:B3D_SYNC_EVIDENCE = '.runtime/m8/sync-' + [guid]::NewGuid().ToString('N')
python -m unittest discover -s tests -p test_m8_sync.py -v
```

測試明確區分模擬觀測的欄位篩選、真實 Blender 重開，以及原生玩家實例回寫。互動視窗、雙城並行與熱更新另由 M08-A01 驗收。

### 本機實測紀錄

Windows x64 整合重跑十項測試全數通過，耗時 77.115 秒。原始請求、回覆與摘要存於開發機的 `.runtime/m8/sync-898461c7`。測試資料由上述指令重建。

| 觀察 | 結果 |
|---|---|
| 同欄競寫、刪除對修改、父級變動、過期解決 | 衝突保留兩方候選及原始值，重新讀取後以手動值提交 |
| 發布成功後模擬收據中斷、雙執行緒重送、CLI 重送 | 只新增一次來源版本和一次同步事件，另一分支不能提交既有提案 |
| 共用材質、撤銷重做、生成物覆寫 | 只變更指定實例，撤銷保留另一人對塔身可見性的修改，生成物矩陣保留最新位置和倍率 |
| Blender 4.5.17 LTS 背景重新開啟 | 離線後原鍵可重送，燈頭永久 ID 仍為 `obj_ead930322a5e4917b5d61a813ef0987f`，位置為 (1, 2, 3) m。燈塔原檔摘要未變 |
| M10 原生執行檔 `.runtime/m10/check/b3d-game.exe` | 第 2 步取回靜態燈頭位置，另只提交玩家位置 (−14, 32, 0) m。未提交速度，車輛位置和試玩觀測不變。目標是隔離測試資產 |
| 模擬觀測 | 測試鏡射與非等比掛載變換的反解、已指定父級的局部位置和暫態欄位排除 |
