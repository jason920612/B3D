# M14　守衛與行人

若要讓兩個世界採用不同的避障策略，可從[雙實例 CLI 與選配評分器](M14_SWAP.md)開始。選配版本需要重新編譯宿主。

[跨區自主步行與單線橋](M14_ISLAND.md)及[居民落點](M14_LANDING.md)沿用 `game.crowd.simulate`，編譯時另啟用 `world`。不提供 `scenario` 時仍執行原沿岸城市模擬。

由專案根執行。含 M9 的原生版本才能推進實體角色。省略 M10 時仍可跑獨立無頭實例。互動遊戲內的 NPC 使用 M10 的時鐘和存檔。

要同時推進多座各有一萬名居民的城市，請看 [沿岸城市模擬與量測](M14_CITY.md)。`game.crowd.simulate` 會回報每座城市的角色移動、查路次數和燈塔任務進度。

```powershell
.\scripts\build_game.ps1 -Headless -Modules assets,physics,play,npc
.\b3d.cmd game npc control --help
.\b3d.cmd game npc inspect --help
```

以下均為協議 1.0 的 `parameters`。範例可透過 CLI 的 JSON 請求或原生 `b3d-game.exe --root <獨立目錄>` 逐行送出。每次使用新的 `request_id`。

## 在燈塔島增加一名守衛

`game.play.start` 的 `targets` 傳入世界 ID。原本的島嶼任務維持不變。

```json
{
  "scenario_id":"island.relight",
  "mode":"headless",
  "npc":{
    "profile":{"period":3,"memory_ticks":60,"range_m":25,"fov_deg":180},
    "agents":[{"entity_id":"guard","position_m":[-12,32,0],"yaw_rad":0,"group_id":"watch"}]
  }
}
```

以回傳的 `play-…` 實例執行玩法步進。於已提交的 tick，以相同實例呼叫 `game.npc.inspect`。以下例子假設到達 tick 30。

```json
{"tick":30,"entity_ids":["guard"],"channels":["sample","memory","goal","trace","blackboard","feedback","steering","control","position_m"]}
```

`game.npc.control` 的 `start` 可藉 `actor` 新增角色。其餘動作為 `pause`、`resume`、`stop`、`set_goal`，後者須附 `goal`，可填座標或分區終點。控制要求與讀取都必須指定目前已提交的時間點，衝突時重新查詢。角色停用時仍走重力和支撐面判定。未入橋的預約可以釋放，已進橋者仍會阻擋入口。

## 重現視線遮擋

在新的獨立實例上依序執行 `game.npc.step`。各次的 tick 是絕對終點。每步可替換權威目標、障礙和未載入分區。此入口不可推進 `play-…` 實例。

```json
{"tick":1,"agents":[{"entity_id":"guard"}],"targets":[{"entity_id":"hero","position_m":[4,0,0]}],"profile":{"period":1,"memory_ticks":3}}
```

```json
{"tick":2,"targets":[{"entity_id":"hero","position_m":[1.2,0,0]}],"bodies":[{"entity_id":"door","position_m":[0.7,0,1.5],"shape":{"half_m":[0.1,1,1.5]}}]}
```

```json
{"tick":4,"bodies":[],"partitions":[{"partition_id":"bridge","loaded":false,"min_m":[0.5,-1,0],"max_m":[1,1,2]}]}
```

再送 `{"tick":5,"partitions":[]}` 驗證門已打開時的互動事件。觀測只保存可見的目標座標，遮擋時報告阻擋者，缺格或查詢配額不足回報 `unknown`。聽覺傳入 `stimuli:[{position_m,range_m}]`，只觸發調查。攻擊和互動要通過當步視線、距離、授權、資源與冷卻驗證。攻擊產生玩法事件，島嶼原有任務沒有傷害或死亡規則。

## 編譯與關聯

`game.npc.compile` 以世界 ID 作為來源容器，`graph_ref`、`blackboard_ref`、`profile_ref` 標記版本來源。自訂內容內嵌於 `graph`、`blackboard`、`profile`，省略內容時使用內建守衛。首次 `game.npc.control` 或 `game.npc.step` 傳入 `source_id` 將編譯圖及同容器導航分片複製到實例。再次發布來源不會自動更換現有角色的圖。

```json
{
  "graph_ref":"alert.1","blackboard_ref":"watch.1","profile_ref":"guard.1",
  "blackboard":{"group.alert":"bool"},
  "graph":{"root":"sense","nodes":[
    {"id":"sense","kind":"sequence","children":["seen","alert","track"]},
    {"id":"seen","kind":"condition","field":"world.visible","equals":true},
    {"id":"alert","kind":"action","action":"set","set":{"group.alert":true}},
    {"id":"track","kind":"action","action":"move"}
  ]},
  "profile":{"node_budget":32,"ray_budget":8,"expansion_budget":256,"switch_margin":250}
}
```

節點支援 `selector`、`sequence`、`condition`、`retry`（`limit`）、`interrupt`（`field,equals`）、`wait`（`ticks`）、`action`（`idle,move,attack,interact,set`）。黑板型別為 `int,number,bool,string,vec3`。欄位有 `self.`、`group.` 與唯讀 `world.` 前綴。群組寫入在下一輪可讀，相同欄位有多名成員寫入時以穩定 ID 順序合併。無界迴圈、單張圖內多寫者與型別不符會拒絕發布。

分區路徑使用角色的 `cell_id` 和 `goal:{cell_id,position_m}`。等級由 `game.crowd.configure` 的 `members` 指定成員，與角色共用 `entity_id` 時會隨來源距離暫停或恢復實體步進。獨立實例可於 `game.npc.step` 傳入 `lod_input` 提供喚醒障礙、來源與配額。近距離預約的 `passage` 可附 `min_m,max_m` 作為橋面範圍。

## 驗收重現

```powershell
.\scripts\build_game.ps1 -Headless -BuildDir .runtime/m14/check -Modules physics,npc -Target b3d-game,m14_steer_test,m14_lod_test
$env:B3D_M14_EXE = '.runtime/m14/check/b3d-game.exe'
$env:B3D_M14_REPORT = '.runtime/m14/results'
python tests/test_m14_behavior.py -v
python tests/test_m14_nav.py -v
python tests/test_m14_lod.py -v
python -m unittest tests.test_m14_cli -v
```

測試使用新暫存根目錄。`B3D_M14_REPORT` 保存行為測試輸入、原始輸出與執行檔摘要。M12 實際串流另需含 `world` 的建置。驗收結論和現有限制請見 [M14 結果](M14_RESULTS.md)。

以含 `play`、`world` 的版本執行跨模組案例時，另設以下環境變數。

```powershell
$env:B3D_M14_EXE = '.runtime/game/build/b3d-game.exe'
$env:B3D_M14_WORLD = '1'
$env:B3D_M14_PLAY = '1'
python tests/test_m14_behavior.py Behavior.test_play_restore -v
python tests/test_m14_nav.py Nav.test_stream -v
```
