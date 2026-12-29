# M18-A04 試玩升降門回寫

編輯器或任何 CLI 呼叫者可在 `game.play.start` 傳入 `lift_door`，選擇已編譯世界內的 `tower_door` 或 `warehouse_door`。預設仍採用開門後隱藏並移除碰撞的行為。指定升降門需要同名網格節點，內建海島、缺少網格及無法反轉的父變換拒絕啟動。

玩家互動成功的同一個固定步，門沿世界 +Z 移動至少一個門高，並讓門底超過屋頂 5 cm。倉庫屋頂高 3.2 m，塔樓高 3.8 m。這是離散式開門，沒有馬達加速或途中掃掠。角色、載具及射線使用同一個抬升後的碰撞盒。顯示與擷取依父層世界矩陣的逆線性變換換算局部位移，保留旋轉和縮放。

## 從試玩到來源

1. 用 `game.play.entities` 查詢指定實例、`expected_tick` 和 `entity_ids`。門的 `position_m` 及 `matrix` 相對父節點，`collision.center_m` 及 `collision.size_m` 取自實際世界碰撞盒。
2. 用 `game.play.capture` 指定實例、`base_revision`、`scene_id`、`tick`、`entities`、`fields`。只接受最新已提交步和該實例清單所綁定的來源版本。速度等暫態欄位列在 `excluded`。角色與門可各自提案。
3. 檢查 `changes`，再以 `game.edit.sync` 的 `commit` 提交選定的 `proposal_id`。只寫局部位置，任務旗標及未提交提案均不會寫回。其他程序可用 `pull` 讀取新版本。重新編譯後，新的實例以提交位置作為初始幾何，既有實例仍持有各自的包。

## 重現

在 Windows 專案根目錄執行，每輪建立新的工作區。

```powershell
.\scripts\build_game.ps1 -Modules assets,physics,play -Headless -BuildDir "$PWD\.runtime\m18\writeback-build" -Target b3d-game -Jobs 2
python -B scripts/check_m18_sync_play.py .runtime/m18/writeback-build/b3d-game.exe
```

無視窗驗收採用 [塔門網格](../../game/editor/tower_door.gltf)，將父層旋轉並套用非均勻縮放，保持初始世界幾何。Windows x64 的 39 筆請求涵蓋跟隨者於 tick 2 更新材質、固定實例保持原包、碰撞變更另開實例、編譯預算不足時保留已發布包。自主玩家在 tick 2532 成功開門，於 tick 5209 完成返港。門局部 Y 從 0 變成約 1.625 m，世界 Z 從 1.8 變成約 5.05 m。只提交門位置後，新程序重新讀取相同位置，重編後新實例的矩陣及碰撞盒與試玩時一致。提交前後逐欄比對整份場景，並檢查匯入來源位元組未變。

每輪輸出 `trace.jsonl`（請求與回應）、原生玩家逐步紀錄和 `report.json`（宿主與包摘要、互動、提交及重新載入結果）。

## 原生圖形讀回

同一建置的 `b3d-island --snapshot --root <branch-data-root> --instance <instance-id> --backend d3d12 --capture <new.bmp>` 讀取已提交狀態和其固定包，輸出一張不含 HUD 的 960 × 540 BMP。可用 `--capture-tick` 檢查指定正整數步。此操作不開視窗、不推進或停止實例。後端可用 `--capabilities` 查詢。單純執行 `--headless --ticks 36000` 仍完成返港，回報 `backend=none`、`frames=0`。

```powershell
.\scripts\build_game.ps1 -Modules assets,physics,play -BuildDir "$PWD\.runtime\m18\writeback-gpu" -Target b3d-game,b3d-island -Jobs 2
python -B scripts/check_m18_sync_play.py .runtime/m18/writeback-gpu/b3d-game.exe d3d12
```

Windows x64、RTX 4060、D3D12 驗收共 60 筆請求，另有 6 幀離屏讀回。以玩家接近塔門的存檔建立另一跟隨者，保留完全相同的鏡頭。此輪在門前排程材質切換，另用 CLI 輸入開門。

| tick | 讀回結果 |
|---|---|
| 2531 | 跟隨者與固定版的舊材質逐位元相同。 |
| 2532 | 固定版畫面不變，跟隨者有 220,308 個像素變色。碰撞版使用另一份包，畫面與新材質版相同。跟隨者拒絕熱換碰撞包。 |
| 2533 | 送出 `interact` 後門升起。畫面改變的 220,308 個像素與上一個材質差異遮罩逐點一致，碰撞盒中心 Z 約 5.05 m。 |

額外輸出 `readback.json` 和各步 BMP，包含裝置、鏡頭、實例、包、畫面摘要及差異統計。此驗收覆蓋原生 GPU 畫面讀回，未量測實體螢幕顯示時序。
