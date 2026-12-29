# 原生物理測試場

[三軸箱體與同時碰撞](M09_ROTATION_DYNAMIC.md)示範如何從 CLI 指定初始四元數、向單一世界施加偏心衝量，再批次核對兩個世界的狀態。

在 Windows x64 下用 MSVC 建置。只需要碰撞、約束與控制器時可關閉畫面。

```powershell
./scripts/build_game.ps1 -Modules physics -Headless -Target b3d-game
./b3d.cmd schema game physics configure --json
./b3d.cmd examples game physics intent --json
```

使用新的工作空間或指定現有工作空間下未使用的實例 ID。以下建立兩個獨立測試場，角色在其中一個向 +X 走一秒。腳底應站在地板上，最後一道射線由角色出發前的正上方落到地板，距離 2 m。

```powershell
$ws = './m9-lab'
./b3d.cmd workspace init lab --path $ws --json
$scene = '[{"entity_id":"floor","position_m":[0,0,-0.5],"shape":{"kind":"box","half_m":[10,10,0.5]}},{"entity_id":"actor","controller":"character","position_m":[0,0,0.9]}]'
./b3d.cmd game physics configure run-p --bodies $scene --workspace $ws --json
./b3d.cmd game physics configure run-q --bodies $scene --workspace $ws --json
$walk = '[{"entity_id":"actor","kind":"character","move":[1,0],"duration_ticks":60,"source":"player","sequence":1}]'
./b3d.cmd game physics intent run-p --expected-tick 0 --ticks 60 --intents $walk --trace --workspace $ws --json
./b3d.cmd game physics inspect run-p --tick 60 --fields '["bodies","events","energy"]' --workspace $ws --json
./b3d.cmd game physics inspect run-q --tick 0 --workspace $ws --json
$ray = '[{"query_id":"floor","kind":"ray","mode":"closest","origin_m":[0,0,2],"direction":[0,0,-1],"t_min_m":0,"t_max_m":4}]'
./b3d.cmd game physics query run-p --tick 60 --queries $ray --workspace $ws --json
./b3d.cmd game physics configure fork-p --restore-from run-p --tick 30 --workspace $ws --json
./b3d.cmd game physics intent fork-p --expected-tick 30 --ticks 30 --workspace $ws --json
```

比較 `fork-p` 與 `run-p` 第 60 步的 `digest`。兩者使用相同的引擎、形狀與後端，沿用第 30 步已開始的 60 步行走輸入。新副本不繼承尚未生效的未來指令。每 240 步保存一次完整狀態，區間內按輸入日誌重算。可用 `inspect --start-tick 1 --end-tick 60` 或 `query --tick 30` 指定過去狀態。存取實例的目錄由 workspace、branch 與實例識別碼決定，和 M6 計數器存檔分開。

## 輸入與責任邊界

* `configure` 回傳配對能力、版本、實例內容及初始摘要。位置用公尺表示質心，時間步固定為 1/60 秒，+Z 向上。`gravity_mps2` 預設為 [0,0,-9.81]。`body_id` 預設沿用 `entity_id`。`shape_id` 預設沿用 `body_id`。手工指定的形狀與幾何版本保存在實例，不改原始資產。`override_conflict=true` 拒絕建置。
* `bodies` 每項包含 `entity_id`、`mode`、`position_m`、`velocity_mps`、`angular_velocity_radps`、`yaw_rad` 和 `shape`。動態可指定 `mass_kg` 及三個主軸的 `inertia_kg_m2`。材質用 `material_id`、`friction` 和 `restitution`。`material_pairs` 每項以 `a`、`b` 指定兩種材質。低速不反彈門檻 `bounce_threshold_mps` 預設 0.2。
* 形狀的 `kind` 可選 `sphere`、`capsule`、`box` 或 `static_mesh`。半徑用 `radius_m`、直立膠囊的中段半長用 `half_height_m`、長方體半尺寸用 `half_m`、三角面用 `triangles` 內的三個局部頂點。局部平移用 `offset_m`。靜態 `convex` 只檢查輸入三角面的單側性，按三角殼查詢。靜態 `compound` 會將 `children` 內各有 `shape_id` 的子形狀展開。動態凹件、任意軸翻滾的箱體、未烘焙縮放及網格對網格連續碰撞均未支援。
* `response` 分 `collision`、`sensor`、`query`。雙方 `layer` 需通過對方 `mask`。角色用 `controller=character`，質心離地預設 0.9 m，車輛用 `controller=vehicle`，質心離地預設組裝高度 0.55 m。角色輸入世界平面 `move`、`look`、`jump` 或根位移 `root_delta`。車輛用 `drive`、`steer`、`brake`。每輪記錄保存在 `control`。運動學平台用 `kind=kinematic` 改速度。力與衝量分別用 `force_n` 和 `impulse_ns`，作用點用 `point_m`。
* `intent` 的 `ticks` 預設 1。設成 0 可先收多筆未來輸入。每筆可指定 `source`、`sequence`、`tick` 和 `duration_ticks`。同來源同序號的不同輸入會被拒絕。需要在中斷後重送整批步進時，同時指定 `--idempotency-key` 與 `--expected-tick`。提交單位為每目標的一次命令，若同批多步在中途失敗，該批次不發布。需要精確隔離單步時用 `--ticks 1`。
* `query` 採雙精度逐圖元解析射線，給定閉區間、雙面三角形和穩定同距排序。`sweep` 需 `origin_m`、`shape` 和 `delta_m`，可加 `angle_rad` 與 `duration_s`。缺區以 `partitions` 中的 `partition_id`、`loaded`、`min_m`、`max_m` 判斷。`status` 與 `coverage` 分列。時間和位置的誤差估計未涵蓋極端病態條件。箱體掃掠可使用 [rotation_axis_world](M09_ROTATION.md) 指定世界座標下的固定轉軸，預設沿 Z 軸。動態箱體世界積分及關節仍限繞 Z 軸。無法完成證明會拋出 `PHYSICS_UNRESOLVED`。

## 重跑驗收

```powershell
python scripts/check_m9.py --exe .runtime/game/build/b3d-game.exe
```

每次建立新的 `.runtime/m9/run-*`，保存建置摘要、測試輸出、原生請求與回覆。兩個後端 `sweep`、`reference` 分別採 X 軸掃描及全配對，使用相同的近距離檢測與接觸解算。兩者可交叉核對廣相漏配對。解析案例另查速度、能量及命中區間。控制器與 M10 共用 C++ 介面，完整試玩、影片及裝置輸入需另行驗收。
