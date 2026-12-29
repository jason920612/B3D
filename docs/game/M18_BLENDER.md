# Blender 遊戲工作區

使用 [M18 共用工作區](M18.md) 的動作目錄。在 3D 視口按 N，選 **B3D → 遊戲工作區**。外掛隨這次 Blender 程序載入，不會更動全域外掛設定。

![實際 Blender 視窗中兩扇門共用幾何，右側面板顯示門 A 的基準與提案](M18_BLENDER.png)

## 開啟方式

- 已在 M8 連接原生場景時，填入目前掛載該場景的世界 ID，按「連接目前工作副本」。M8 面板繼續負責原生變更掃描、拉取及同步。對同一筆位移請只選一個面板提交。
- 從 CLI 對已匯入的世界執行 `game.editor.open`。預設將每個世界第一個掛載場景的中介網格轉為新的 Blender 場景，從頂端場景選單切換。若指定 `blend_file`，只會開啟副本，須能用永久 ID 集合唯一配對。需要完整原生材質、約束和動畫時，優先使用 M8 已連線的工作副本。

在專案根目錄執行以下 PowerShell 範例，先將路徑與世界換成已匯入的資料。

```powershell
$request = @{
    protocol = '1.0'
    request_id = [guid]::NewGuid().ToString('N')
    workspace = (Resolve-Path '.\studio').Path
    branch = 'main'
    operation = 'game.editor.open'
    targets = @('harbor', 'orchard')
    parameters = @{ surface = 'blender'; panel = 'level' }
}
$request | ConvertTo-Json -Depth 8 -Compress | python -m b3d execute --stdin --json
```

## 從門的位置到已提交版本

1. 在視口選取已配對的門，使用 Blender 移動工具。可多選不同 ID。選擇「局部位置」只送出相對父物件的位置，依場景比例換算為公尺。
2. 按「暫存」將目前選取與欄位寫到該世界的私人檢查點。按「比較」向共用同步服務送出提案。讀取基準、提案與下方回覆，必要時複製完整結果查閱。變更選取或再移動後需重新比較。
3. 按「提交已比較提案」。成功後以新的編輯 ID 撤銷或重做。這些動作建立共享來源版本，與 Blender 的本機 Ctrl+Z 分開。從 M8 入口使用「拉取」同步視口，從中介網格入口可重新開啟已發布版本。
4. 以 `game.editor.recover` 指定 `surface=blender` 時會開新的復原工作副本。位置、矩陣、渲染可見性、父物件及底色可在視口預覽，其餘保留在回覆的草稿。按「重新比較原檢查點的全部變更」重驗原始候選，確認後才提交。此按鈕不會納入後來的本機移動。

## 進階動作及附屬視窗

18 個工作區按用途篩選動作。輸入搜尋詞會搜尋整個目錄。選取後填寫目標、基準與參數 JSON，支援貼上、複製 CLI 請求與複製完整回覆。參數預設為目錄範例，執行寫入前請核對其中的 ID。場景有多次掛載時，以 `game.editor.plan` 明示每筆變更的 `scene_id` 和 `mount_id`。

單場景寫入衝突時，面板列出基準、目前與提案。按「目前」「提案」或輸入手動值後按「手動」，都會透過 `game.edit.resolve` 產生新候選。檢查變更後按「提交解決提案」才會更新共享版本。多目標部分失敗時，請從完整結果逐項讀取衝突，再對各自場景呼叫解決動作。

「圖與時間軸」沿用同一批編輯階段開啟附屬視窗。選取和錯誤由事件匣送回 Blender，介面鎖定、非物件模式或進行變換時等待安全點。此通道不接受執行命令。附屬視窗看不到尚未發布的 Blender 拖曳過程。

## 實機檢查

在 Windows 執行 `python scripts/check_m18_blender.py`，使用獨立桌面及全新的測試工作空間。測試資料是兩個世界各一份帶父子關係與共享網格的場景。檢查 Blender 真實視窗、動作可選性、請求複製、跨程序選取、草稿隔離、提案、提交、撤銷、重做及另一個 CLI 的讀回值。輸出位於 `.runtime/m18/blender-*/`，含 Blender 日誌、操作軌跡、畫面、啟動時間與 CLI 日誌。選取動作只驗證入口接通，M18-A01 的每一項完整領域流程仍需個別證據。

[本次操作軌跡與 CLI 摘要](M18_BLENDER_TRACE.json) 來自 Blender 4.5.18 LTS，建置 `4b433dc91dcc`，一個互動視窗。18 個工作區在當次目錄中共 128 個相異動作。測試透過 Blender 計時器呼叫原生操作器，未模擬滑鼠點擊。門 A 提交、撤銷、重做後局部 X 依序為 1.5、2、1.5 公尺。遠端改到 1.75、本機提案 1.25 後回報 `REVISION_CONFLICT`。以手動值 1.5 重驗後，CLI 仍讀到 1.75，提交解決提案後才變為 1.5。另一城的門 A 維持 2，門 B 維持 7。該次啟動 145.09 秒，整個測試 Blender 程序運行 201.36 秒。先前兩次受啟動時間影響而逾時，這些時間未用作互動延遲。

只驗證同一批操作器和衝突鏈時，可用 `python scripts/check_m18_blender.py --background`。背景模式略過視窗、剪貼簿及截圖。跨入口比對使用 `python scripts/m18_blender_cases.py --config config.json --cases cases.json --output out`，配置取自 `game.editor.attach` 的 `result.config`，案例為含 `panel`、`operation`、`targets`、`parameters` 和可選 `base_revision` 的陣列。請指定獨立測試工作空間和空目錄，案例將實際執行寫入。
