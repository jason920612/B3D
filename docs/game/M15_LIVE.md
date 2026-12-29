# M15　玩家連線的推送與預測

在[本機伺服器](M15_START.md)開啟島嶼，玩家或觀眾以 `game.net.join` 加入後，將回覆的 `connection_id` 和 `authority_epoch` 交給 `game.net.stream`。客戶端可在同一條 TCP 連線連續接收已提交的可見狀態。其他程序仍能以同一玩家的 `game.input.submit` 排入動作，也能用 `game.net.inspect` 查詢裁決與 `streaming`。每條串流對應一個實例和一位已確認基準的參與者。

## 執行方式

沿用相同工作區及同版玩家與伺服器。下例在 Windows 建置並驗證，測試會自行建立臨時工作區。

```powershell
$build = '.runtime/m15-live/build'
.\scripts\build_game.ps1 -BuildDir $build -Headless -Modules assets,physics,network,play,world -Target b3d-server,b3d-client
python -B scripts/check_m15_live.py --server "$build/b3d-server.exe" --client "$build/b3d-client.exe" --out .runtime/m15-live/results.json
```

想手動接收時，可在已啟用 `realtime=true` 的世界呼叫下列請求。先替換為加入時使用的玩家名稱、實例名稱及取得的連線和任期。用 `b3d-client --root <工作區> --request` 傳入一行 JSON。若由管理員手動推進世界，需在另一個終端執行 `game.net.step`。串流在要求的步數結束後回傳報告。

```json
{"protocol":"1.0","operation":"game.net.stream","request_id":"island-frames","targets":["island"],"parameters":{"caller":"p1","authority_epoch":"<epoch>","connection_id":"<connection>","ticks":60}}
```

一般推送使用 `delivery=direct`，`ticks` 為自訂閱後起算的 1 至 3,600 步。驗證用的 `delivery=loss` 需要至少 720 步。這個設定在應用層安排延遲、亂序及丟包，底層仍走本機 TCP。它無法代表實體網路的延遲、壅塞與吞吐量。

每位訂閱者的待送佇列上限為 256 幀。超過時該串流會以 `RESOURCE_EXHAUSTED` 停止，請重新訂閱。手動步進時採用小批次並留時間給客戶端接收。單次提交超過上限，或前批尚未送完就排入過多幀，都可能達到此限制。驗收程式在 A03 每批推進 12 步，A04 每批推進 45 步。

## 驗收範圍

- **M15-A03**　玩家拿取鑰匙並間歇移動，觀眾同時訂閱前 60 步。前 600 步延遲三步，每第十包丟棄，每第十七個倖存包再延遲四步。第 300 步移除接收基準，最後 120 步正常投遞。用 `samples` 逐筆核對 `due_tick`、套用時序與同一步的權威摘要，另用 `inspect` 的完整快照比對最後結果。第二個全新工作區從相同輸入重跑，`first_divergence` 記錄第一個不同的樣本。
- **M15-A04**　另開兩個 `profile=platform` 的物理實例，分別用玩家 `p1` 在第 6 步跳躍，持續前進至第 90 步。預測組設定 `prediction=true` 並以 `bias_tick=20` 施加單次位置偏移，對照組關閉預測。逐步比較兩個權威世界的位置、速度、起跳、支撐物、幾何版本及累計衝量。用原玩家的 `game.net.inspect` 加上 `shot_tick` 查第 84、85 和 72 步的視線，驗證開門、關門、過期及觀眾與離線連線的限制。這項物理案例限定移動平台、箱子和定時門。
- **即時推送**　另開 `realtime=true` 島嶼接收 60 步。接收期間沒有管理員步進或輪詢。這項檢查確認主動推送，不作為 S1 主機負載認證。

檢查程式使用獨立的伺服器和玩家執行檔，A03 與 A04 採固定模擬步進以控制時序。輸出包含兩個執行檔摘要、投遞及修正樣本、事件、歷史查詢和即時推送紀錄。詳見[驗收程式](../../scripts/check_m15_live.py)。

## Windows x64 實測

開發機上的本機 TCP 回環記錄如下。原始報告 `.runtime/m20/net-live-windows.json` 的 SHA-256 為 `53973dcdd04ca3bda72afae2a0c6276511c5df7bef705598c62ee2f307d90a13`。重跑時實際訂閱時間、起始步與執行檔可能不同，請核對逐步結果。

| 項目 | 實測結果 |
|---|---|
| A03 投遞 | 每輪丟棄 60 包，忽略 32 個過時樣本，完整重同步一次，第 601 步恢復同一步的可見摘要。最大位置修正 0.033 m。 |
| A03 事件及回放 | 鑰匙只成功領取一次，兩次獨立程序的 720 筆樣本與事件相同。觀眾同時接收 60 步，沒有玩家背包欄位。 |
| A04 預測 | 第 19 步預測下一步 Y 為 0.4 m，第 20 步收到 Y 為 0 m，第 21 步的偏差歸零。共重算 186 步，預見動態接觸後第 62 步停止預測。 |
| A04 權威對照 | 兩局各 85 組輸入。第 6 步起跳一次，第 65 步首次產生箱體衝量，總計皆為 58.16 N·s。90 步的位置、速度、支撐物、起跳、門版本和衝量都相同。 |
| A04 查詢 | 第 90 步查詢第 84 步，幾何版本 1 可見。第 85 步的版本 2 遮擋。第 72 步已超出 15 步歷史窗，未命中。查詢前後目前狀態相同，觀眾及已離線玩家均被拒絕。 |
| 即時串流 | 第 12 步訂閱，收至第 72 步，60 幀全數與同一步伺服器摘要相符。從啟動客戶端至收到報告約 1.09 秒。 |
| 串流限制 | 一次提交 257 步，權威世界正常前進，接收端回覆 `RESOURCE_EXHAUSTED`。重新訂閱後中途離線回覆 `PERMISSION_DENIED`。另一個世界在兩次中斷期間仍依序提交兩步，接收摘要正確。 |

## Linux 與新海島地圖的聯測

[三次執行的核對摘要](M15_LIVE.json)保存各組原始報告、客戶端及專服執行檔的 SHA-256。三份報告內的 `A03` 與 `A04` 分別逐欄相等。摘要採用 Python 的 `json.dumps(section, sort_keys=True, separators=(",", ":")).encode()` 計算。每個平台的玩家和專服都透過本機 TCP 溝通，未跨實體電腦或混用不同版本的執行檔。

- **Linux x64**　WSL2 中使用 Clang 21 以 `B3D_SERVER_ONLY=ON` 編譯。第 1 至 61 步間收到 60 幀，完整重同步一次。兩輪 720 步投遞與兩局 90 步平台預測通過，背壓和撤銷均未使對照世界停滯。
- **Windows 海島聯測**　在同一建置啟用 `assets,physics,network,play,world`，重編 M5 來源烘焙的海島及網路模組。[地圖測試](../../tests/test_m10_island_sources.cpp)驗出 1 座燈塔、10 棟住宅、1,000 名居民及 600 公尺道路，60 個來源段切成 62 個分區片段。重新執行上述玩家連線驗收，從第 6 步收到第 66 步。這次連線測試覆蓋港口拾取與移動，未以連線玩家走完整條任務路線。
- **研究套件**　新海島和多人來源的聯集有 193 項輸入，含 17 份網路檔案。`game.research.source` 已用明列模組讀回兩份即時串流來源，兩份均不可透過研究補丁改寫。舊 Seawall 快照仍為 175 項。此處核對的是工作樹與來源包選取規則，尚未驗證新版正式交付 ZIP。
