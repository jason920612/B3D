# M17 有限三維液槽

[volume.cpp](../../game/effects/volume.cpp) 在 `liquid` 增加 `model=volume3d`。每槽 1 m³，使用 4×4×4 個控制體積、Z 向上、固定 60 Hz。可在一個世界開啟雙槽隔板，並在同一步對六自由度球體施力。另一個世界可保留原始水位與隔板。既有的[均勻直槽](M17_LIQUID.md)、[固定 U 管](M17_COUPLING.md)和碼頭任務未自動換模型。

## 操作

以包含新版 effects 的原生宿主執行。沿用[建立工作空間的步驟](M17_START.md)。下列 PowerShell 7 指令在第一個世界破壞隔板、偏心載重並還原。第二個世界只作自然浮沉。再次提交寫入前請確認實例版本，並以 `schema` 查詢操作參數。

```powershell
.\b3d.cmd schema game.effects.configure --json
$r = .\b3d.cmd game runtime create active reference --fixture counter --workspace $ws --json | ConvertFrom-Json
$ids = @($r.result.items.instance_id)
$tanks = '[{"system_id":"gate","type":"fracture"},{"system_id":"tank","type":"liquid","model":"volume3d","level_m":0.2,"second_level_m":0.8,"partition_system_id":"gate","sealed":true,"coupling":"two_way","body":{}}]'
.\b3d.cmd game effects configure @ids --systems $tanks --tick 0 --workspace $ws --json
.\b3d.cmd game effects trigger $ids[0] --system-id gate --entity-id gate --tick 2 --source demo --sequence 1 --kind load --payload '{"work_j":10,"point":[0,0,0]}' --workspace $ws --json
.\b3d.cmd game effects trigger $ids[0] --system-id tank --entity-id tank --tick 2 --source demo --sequence 2 --kind load --payload '{"force_n":[3,6,-2],"point_m":[1.5,0.5,0.75]}' --workspace $ws --json
.\b3d.cmd game effects step @ids --steps 60 --workspace $ws --json
.\b3d.cmd game effects inspect @ids --system-id tank --fields '["components","cells","body","exchange"]' --workspace $ws --json
.\b3d.cmd game effects restore $ids[0] --tick 1 --workspace $ws --json
.\b3d.cmd game effects step $ids[0] --steps 59 --workspace $ws --json
```

## 模型與單位

- `level_m` 和 `second_level_m` 是初始參考水量除以 1 m²。省略第二個欄位只建一槽。實測水深由濕格佔據體積除以截面積，受壓時稍低於參考水深。原點為第一槽左下底角，第二槽沿 +X 相接。`origin_m` 與 `velocity_m_s` 描述整座槽的等速平移。格內和球體的座標、速度及角動量使用此慣性座標系。系統的 `momentum_kg_m_s` 為液體在世界空間的平移與相對動量總和。
- 每格邊長 0.25 m。初值用單調水頭反解分層水量。若格底為 z、濕體積為 W、質量除以 1000 kg/m³ 得參考體積 V，水頭為 z + W/0.0625 + p/(1000g)。密度為 1000V/W，乾格為零，表壓 p = 35² max(密度 − 1000, 0)。此處 35 m/s 是此近似模型的壓縮參數。表面格可部分充填。
- 每步 96 子步，連通面以 0.105 m²/s 乘水頭差加上有界相對速度通量。量由供體現存水量限制，每面只轉移一次。相對滑移速度上限 2 m/s，阻尼率 7 s⁻¹。這是低速壓頭導流模型，未求解完整自由表面波動、紊流、飛濺粒子或任意形狀水域。壓力驅動的流量屬耗散式傳輸，相對滑移動量另有帳目。
- `grid` 依 x + nx(y + 4z) 排列，nx 為 4 或 8。每格 `face_out_m3` 記錄朝三個正軸的共用面有號流出，負軸流入由相鄰格讀取。封閉外壁和未破裂隔板無通量。透過 `before_m3 + source_m3 + net_m3` 重建 `volume_m3`。格間搬運同時轉移動量和格內自旋，以兩格中心的力臂差補足固定原點角動量。`pressure_residual_pa` 取有水可供應的連通面中最大水頭差換算的壓差，反映剩餘驅動力。
- `pressure_energy_loss_j` 是導流前後重力與壓縮能減量，含滑移造成的改變。`slip_potential_change_j` 為一階滑移貢獻估計，`slip_support_loss_j` 是滑移動量阻尼造成的平動能損失。這些量不應重複相加。本模型沒有包含完整流場動能與熱轉移的能量閉合證明。

## 固壁、供水、破裂

使用 `kind=flow`、`payload={"cell":0,"rate_m3_s":0.1,"duration_ticks":60}` 從有限源槽供水 0.1 m³。負流率由上而下排水。供水按層分配至可用空間。預設 `source_m3=1`。只支援有蓋槽。全截面活塞以 `payload={"cell":0,"pistons":[{"area_m2":1,"stroke_m":0.02}]}` 壓入 2 cm，僅當步生效。累計蓋高限 0.975 至 1.10 m。槽體和水量在每個連通分量獨立核算，滿槽以未壓縮參考量核算容量。容積不足回 `EXECUTION_FAILED` 和 `deficit_m3`，保留先前提交。

`partition_system_id` 監聽同世界的 `fracture.break`，也可由 `release` 指定 `{"anchor":"partition"}`。在當步求通量前更新連通分量，記錄 `water.connected`。破裂當步同時計入載荷與活塞。`settled_tick` 記首次兩槽水深差低於 1 mm 的步數，長期穩定還需觀察後續水深與壓差。

## 浸入球體

設定 `coupling=two_way` 與 `body={}`。半徑預設 0.09 m，可用 0.03 至 0.20 m。質量預設 1.5 kg，可用 0.1 至 100 kg。初始中心 `position_m` 必須使整球在槽內，預設單槽 [0.45,0.5,0.45]、雙槽 [1.45,0.5,0.75]。可設 `velocity_m_s`、`omega_rad_s`、單位四元數 `orientation_wxyz`。載重 `force_n` 作用一個 tick，`point_m` 為槽座標，限球內或球面，省略時取球心。

以球心垂直投影所在格柱的液面計算浸入球冠，浮力和相對阻力在球冠形心施加，等量反向衝量記入該處濕格。此為浸入式點耦合，`displaced_m3` 用於算浮力，未從流體網格排除球體積。球體會平移和旋轉。接觸以相對移動壁速度求有限半徑球的最早撞擊，接觸後法向相對速度為零。兩槽連通後若有球體，兩蓋位置及運動必須相同。此版未支援階梯頂蓋或任意剛體外形。

`exchange` 以步前後動量差扣除外力、重力、支座和壁面衝量，分別估算球體與液體的介面衝量和角衝量。固定原點取槽原點。`wall_hits` 含撞擊步內比例與衝量，`wall_work_j` 記活塞對球的功，`wall_loss_j` 含球的法向耗散及液體壁面滑移修正。`wall_tests` 統計格面相對流速檢查及球面掃掠。液體沒有獨立高速粒子，穿壁觀測只涵蓋格面通量和球體掃掠。

見[逐格及交換驗收](M17_VOLUME3D_TEST.md)。長追蹤建議分批 60 步執行，避免超過單批儲存額度。
