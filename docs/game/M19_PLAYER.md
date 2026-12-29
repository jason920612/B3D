# M19 玩家試玩、回放與多人裁決

以下操作使用獨立的 `island.relight` 遊戲副本。世界識別碼和種子隨案例固定，幾何與任務採 M10 內建示範。沒有讀寫正式場景、外部模型或服務。試玩只驗證遊戲狀態，畫面標示為 `visual=unverified`。

## 建置與首局

如需觀察不同世界和種子對倉門位置與天氣的影響，可另選 [lighthouse_layout_v1](M19_MATRIX.md)。舊版僅支援預設配置的宿主須重建。

在專案根執行以下 PowerShell 指令。若工作空間已存在，直接使用該路徑，略過初始化。

```powershell
.\scripts\build_game.ps1 -Headless -Modules assets,physics,play,network,trial -Target b3d-game
$ws = '.\coast-qa'
.\b3d.cmd workspace init coast-qa --path $ws --json
.\b3d.cmd schema game.trial.island --json
$run = (.\b3d.cmd game trial island coast --suite-id lighthouse_route_v1 --seed 42 --workspace $ws --json | ConvertFrom-Json).result
$run | Select-Object verdict,reason,events,reward_count,replay_id
```

規則策略 `driver_rules_v1` 只取得 M10 公開觀察。每步經 `bind_player` 授權下的 `submit_input`、`scheduled_tick` 推進，逐筆保留角色、序列、目標 tick、動作與接受結果。每局先試送另一角色的空動作，應在 `rejected` 留下 `PERMISSION_DENIED`。獨立裁判讀取 `authority` 的任務里程碑、登階與維修結果，依序驗證接任務、取保險絲、駕車經城市、塔前下車、登階進塔和修復。回港時還須確認燈亮、保險絲用完、獎勵一次。

另一個 CLI 可用 `external_frames` 交付每 tick 一組正常玩家動作，空陣列表示該步不操作。例如以 `--file` 讀取以下參數檔。輸入耗盡且尚無判決時為 `inconclusive`。要逐步互動可直接使用 M10 的 `game.player.observe`、`game.input.submit` 與 `game.play.step`，再將已記錄的動作交由本命令在新局複驗。

```json
{"suite_id":"lighthouse_route_v1","seed":42,"external_frames":[[{"action":"interact","value":true}],[{"action":"ui","value":"accept"}]]}
```

## 雨天卡點及交接

```powershell
$rain = (.\b3d.cmd game trial island coast --suite-id lighthouse_rain_blocked_v1 --seed 7 --workspace $ws --json | ConvertFrom-Json).result
$rain | Select-Object verdict,reason,stop_reason,failure_event,reduced,replay_id
.\b3d.cmd game trial island coast --replay-id $rain.replay_id --workspace $ws --json
.\b3d.cmd game trial island coast --replay-id $rain.reduced.replay_id --workspace $ws --json
```

雨天副本封住倉庫門，保留 `door_sealed` 事件與停止原因。縮減器裁掉首次拒絕後的動作，在新副本核對同一事件、對象、tick 與判決後才發布縮減紀錄。這只保證已驗證的較短前綴。原始紀錄保留不動。

每份 `replay_id` 對應分支內的完整報告。使用相同宿主與平台，在另一工作空間以 `recording` 附上原始 JSON 的 `result` 及 `replay_id` 即可重驗。直接保留原始 JSON 可避免轉存時改變浮點數。回放檢查內容摘要、執行檔摘要、世界、平台及重建的初始快照，再執行原動作。以 `replace` 傳入一筆含 `tick`、`actions` 的物件可另開分歧副本。回傳 `first_divergence` 的 tick、實體、欄位與前後值。若較精細的內部差異未收錄於 `state_fields`，欄位顯示 `digest`。編輯器可取 `timeline.events` 查看關鍵事件、狀態與分歧。

## 多人案例與驗收

```powershell
.\b3d.cmd game trial island coast --suite-id key_contest_v1 --seed 11 --workspace $ws --json
python scripts/m19_player.py
```

`key_contest_v1` 在 M15 的本機權威世界讓兩名玩家同 tick 爭取 `lighthouse_key`，各自重送輸入，得主斷線後重連。再從同一種子重做固定事件序列，比對兩份裁決、得主和外部寫入數。此案例未經真實網路傳輸，另由 M15 驗收伺服器與用戶端連線。

驗收程式會在 `.runtime/m19/island-*` 新建工作空間。可用 `--binary` 指定獨立編譯的 `b3d-game.exe`，以 `--only A01`、`--only A03` 或 `--only A04` 單獨重驗。A01 第二個 CLI 使用首局記錄的逐步動作。A03 在第二工作空間匯入原始失敗包，另驗證縮減前綴和首次移動改為空動作的分歧。A04 另開 CLI 核對重播。成功時 `results.json` 列出各局識別碼。

另以 `python scripts/m19_player.py --only A02` 啟動兩世界、各三種子的燈塔流程，確認撤銷一次派工後六局各發布一次且同時不超過兩局。

## 本機驗收紀錄

Windows x64、MSVC 19.44 Release，使用 `.runtime/m19/player/b3d-game.exe`，SHA-256 為 `45039dc1289ab16cf3e196484afbc2ea701f4b11c0f07973b18f03a8cb4cefc9`。以下皆經原生宿主與 Python CLI 實跑。未驗收視窗、音訊、GPU 或外部模型。

| 項目 | 結論 | 可核對的觀察 |
|---|---|---|
| M19-A01 | 通過 | 規則玩家和另一 CLI 分別在 tick 2、129、1288、2477、2566、2817 抵達六站，依序登上三級階梯，各獲一次獎勵，5207 回港。兩局逐 tick 相同，越權輸入均遭拒。 |
| M19-A02 | 通過 | `harbor`、`orchard` 各跑種子 7、11、19，撤銷一次後共七次嘗試，六局全部成功且各發布一次，最高並行兩局。工作識別碼 `game_c071fa6a5a114ebb8c2010945bb3bafc`。 |
| M19-A03 | 通過 | 原局 403 tick，在另一工作空間重現。縮減至首次拒絕的 119 tick，維持相同失敗事件。第 3 tick 取消移動，分歧位於 `p1.position_m`，X 從預期的 −13.9333 m 變成 −14 m。 |
| M19-A04 | 通過 | 第 1 tick `alice` 取得鑰匙，`bob` 收到 `already_taken`。得主成功重連，隔離重播與另一 CLI 都取得相同裁決，外部寫入為 0。 |

本機證據索引為 `.runtime/m19/island-qnewg2t5/results.json`（A01、A03、A04）與 `.runtime/m19/island-59hyc3x8/results.json`（A02）。完整報告依各索引的識別碼保存在同目錄下的工作空間。這些路徑屬於本次執行，再次驗收時會新建目錄。
