# M8　Blender 互動工作副本

建議先依 [M5 快速開始](../M5_START.md) 在**新工作空間**建立燈塔。以下指令使用原始碼版的 `b3d.cmd`、已保存的工作空間路徑 `$ws` 和 M5 建造結果 `$reply`。連線時會建立一個額外的原生檔和獨立的 Blender 偏好設定，並只在這個程序載入 B3D 面板。

```powershell
$file = $reply.result.artifacts.blend
$key = [guid]::NewGuid().ToString()
$import = .\b3d.cmd game asset import --target Beacon --format blend --path $file --scene Beacon --workspace $ws --idempotency-key $key --json | ConvertFrom-Json
$rev = $import.result.items[0].revision
$open = .\b3d.cmd game blender attach --target Beacon --mode interactive --base-revision $rev --workspace $ws --json | ConvertFrom-Json
$conn = $open.result.items[0]
$conn.gui_status
```

在 Blender 的 3D 視窗按 N，切到 **B3D**。由「物件」選取 `Beacon_Lamp`，按「定位永久 ID」。變換結束後可在「本機差異」檢查數值。若只想改燈頭顏色，先按「複製首槽材質再改色」，再改這份材質的基色，避免連帶改變其他物件。

1. 「送提案」保存本次差異。按「提交」才會建立場景新版本。提交期間繼續修改會保留這些後續差異，須再送一次提案。
2. 「拉取」取回該場景的已提交值。尚有本機修改時會停止套用。若無法對應遠端的新物件或材質，請另存本機副本後重新連線。拓撲、節點圖、新物件與材質槽結構應另存後重新匯入。
3. 每個按鈕發出的協議與回覆保存在 `gui_config` 同層的 `gui_*.json` 與 `gui_*.reply`。中斷時可按「重送上一筆」使用原來的冪等鍵。衝突以 CLI 的 `game.edit.resolve` 檢閱處理。
4. 裝有整合遊戲執行檔時，可指定世界與清單摘要後按 **Play**，或以「用私有快照試玩」將當前未儲存的工作副本編成私有清單。快照附上父版本。**Stop** 只停止欄位內指定的實例。視窗不同步回寫創作來源。
5. 由 CLI 對同一試玩實例執行 `game.render.capture`，需包含 `instance_id` 平面。在面板填入回覆中的畫面任務 ID、從 0 起算的視角序號及以左上角為原點的像素座標，按「定位畫面命中物件」。面板會核對試玩實例、清單版本與 ID 平面摘要，無法唯一對應時保持原選取。

關閉連線前，先保存想保留的本機提案。斷線會停止同步，Blender 視窗仍由操作者自行關閉。

```powershell
.\b3d.cmd game blender detach --target Beacon --connection-id $conn.connection_id --workspace $ws --json
```

## 驗收範圍

- `python -m unittest discover -s tests -p test_m8_gui.py` 僅檢查差異投影與協議驗證。
- `python scripts/check_m8_gui.py` 另建 Windows 測試桌面，不切換使用中的桌面。以真實 GUI 的計時器驅動外掛操作，同時用兩個獨立 CLI 更改雙城。原始場景、版本、連線與畫面的位置記於 `demo/m8/gui/run-*/gui.json`。該報告只驗 M08-A01 的編輯與重開部分。熱更新與執行畫面須另以整合遊戲建置驗收。
- `python scripts/check_m8_gui_frames.py <前一步的 run 目錄>` 須先建置含 render、assets 和 play 的圖形宿主。兩城分別向 +X 移動 1,000 和 2,000 公尺，避免遮住原燈塔。依燈塔 `Postcard` 相機擷取兩個試玩實例的離屏畫面，使用 `unlit` 及 `allow_degraded=true` 比對基色，降級清單附於畫面清單。兩實例的輸入相同，僅視窗實例在 tick 3 採用改色版。比較 tick 2 和 3 的位置、朝向、任務、圖檔摘要和燈頭命中像素，成功寫入 `frames-*/frames.json`。這項檢查使用已提交的遊戲狀態重繪，沒有量測實際螢幕色彩。

## 本機測量

Windows x64，Blender 4.5.18 LTS。實測記錄位於 `demo/m8/gui/run-jxpwlctg/gui.json`。第一次啟動未在 60 秒內就緒，延長等待後成功。第二次已完成燈頭位移，但測試誤將共用日誌截止點當成各城市的提交版本。修正判定後沿用同一隔離測試工作空間的已提交版本，另開工作副本，保留先前兩次紀錄。

| 檢查 | 觀察結果 |
|---|---|
| 連線及 GUI | 1 個真實 Blender 視窗，`background=false`。計時器呼叫面板操作，截圖 SHA-256 為 `bf7e4e4d082d57e1471ee7f263ba5afbfb3cf2f1a93a610cc628c93b4e9b292f`。 |
| 燈頭 | `obj_3ca04a1262d741f8aafe22a603ee5f92` 的 X 由 0.125 m 移到 0.25 m。另一次提交將首槽線性 RGB 改為約 (0.025, 0.95, 0.22)。重開核對位置、ID 和顏色。 |
| 雙城 | 兩個 CLI 由同一截止版本分別提交海港城與果園城。重新匯入協作合成結果並重開核對，第二棟 Z 倍率為 1.35、1.65，第一棟均保留藍色。三份原始 Blender 檔的前後摘要相符。 |
| 雙實例 | 記錄於 `demo/m8/gui/run-jxpwlctg/frames-104zjjoy/check-x82ovou3/frames.json`，同層 `requests.jsonl` 保存 17 筆原生請求與回覆。兩個 tick 的位置、朝向、接地、駕駛、燈塔和任務狀態相符。確認遊戲視窗已開啟，並在每張離屏畫面命中 2,287 個燈頭像素。 |
| 更新邊界 | tick 2 兩張圖和 tick 3 固定版的 PNG 摘要相同。燈頭線性 RGB 為 (1, 0.76025, 0.25)。只在 tick 3 採用新版的視窗實例變為 (0.02499, 0.94971, 0.21997)。以永久 ID 回查來源一致。 |

實測以 `.runtime/game/build/b3d-game.exe` 和 `.runtime/m10/check/b3d-island.exe` 的隔離副本執行，兩個執行檔的 SHA-256 附在 `frames.json`。若視窗程式與宿主分開建置，重跑時用 `--player .runtime/m10/check/b3d-island.exe` 指定。試玩是透過原生請求開啟，Blender 面板的私有快照和 Play／Stop 按鈕未單獨操作驗收。
