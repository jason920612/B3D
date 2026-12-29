# M10 自主玩家與往返驗收

[自主玩家](../../game/play/bot.cpp)以每步的公開觀測決定下一包動作。每位玩家、每個實例各持有一份可序列化的策略狀態。策略只使用任務、對話、路標的相對方位與距離、準星目標、自身接地與受阻狀態、車速及任務結果。策略不查詢世界實體清單，也不寫入角色位置或任務狀態。

## 重跑離線案例

建置含 play 的獨立遊戲後，在專案根目錄執行下列指令。驗收工具使用 Python 標準庫，遊戲本體可獨立啟動。

~~~powershell
python scripts/verify_m10_bot.py --binary .runtime/game/build/b3d-island.exe
~~~

工具每次在 `.runtime/m10/bot` 建立新目錄，列印路徑後執行無視窗自主試玩及無視窗重播。保留逐步 `island.jsonl`、原始輸出 `headless.json`、`replay.json` 和錯誤輸出。成功時另有 `report.json`，含執行檔摘要、地標抵達步、關鍵操作步及末步權威摘要。遊戲在回放時核對每一步的摘要，發生差異時停止。加上 `--windowed-replay` 可在無視窗驗收完成後以遊戲視窗播放同一軌跡，未啟用時報告標示 `not_run`。實機控制器及音訊設備需分別驗收。

直接啟動時，請選擇尚未存在的軌跡檔。

~~~powershell
.runtime/game/build/b3d-island.exe --headless --trace journey.jsonl --ticks 36000
.runtime/game/build/b3d-island.exe --headless --replay journey.jsonl --ticks 36000
~~~

## 觀測與操作

| 階段 | 公開條件與輸入 |
|---|---|
| 接任務及取件 | 準星對準守塔人後互動，選擇接下維修。碰到障礙才跳，門前先嘗試拾取，再開門、取保險絲並重新按一次互動。 |
| 前往燈塔 | 靠近車輛後上車，按前方路標調整轉向。依距離限制速度，使用低於濕地制動能力的 2.8 m/s² 計算減速曲線。距目標少於 0.5 m 且車速小於 0.1 m/s 才嘗試下車。 |
| 修復 | 步行登階、開門，準星指向配電盤且落地後發送 `repair`。第一次在第 119 步發送 `cancel`，重新發動並等候第 120 步提交。 |
| 回港 | 原路倒車回港，下車確認 `returned`、燈塔已通電、獎勵為一且保險絲為零。驗收工具另核對六站及返港順序。 |

## 策略狀態

`bot_actions(policy, observation)` 初次傳入空物件。呼叫端應先檢查回傳後的 `policy.done` 與 `policy.failed`，兩者皆未設真才提交動作並推進一步。內嵌呼叫可於初始物件指定 `max_ticks`、`stall_ticks` 與 `max_retries`，預設分別為 36,000、150、3。

同一目標連續 150 步未縮短至少 5 公分，先後退或煞車 15 步，再對準路標。回到相同位置不會刷新最佳距離。超過重試次數回報 `no_progress`，超出總步數回報 `tick_budget`，返港時交易結果不符回報 `invalid_reward_state`。最後觀測由執行程式輸出，使用 `--trace` 可保存失敗前的全部輸入。

[原生單元測試](../../tests/test_m10_bot.cpp)僅檢查策略決策、序列化、停滯及步數上限。完整通關須使用[驗收工具](../../scripts/verify_m10_bot.py)實跑。
