# M17-P03　有限直槽

對照 [A05 與 A06](M17.md) 及[密閉槽反例](research/ENERGY.md)。`game.effects.configure` 的 `systems` 可放下列設定，數值使用 SI，Z 向上。範例把浮標底部綁在槽內的垂直導軌。

```json
{"system_id":"dock","type":"liquid","entity_id":"pier","area_m2":1,"height_m":1,
 "level_m":0.2,"buoy":true,"signal_z_m":0.35,"source_m3":1,"coupling":"one_way"}
```

以 `game.effects.trigger` 送出下列輸入。每秒注入 0.3 m³，持續 60 步。步長 1/60 秒時最終水深 0.5 m，浮標底部因阻尼稍後才接近 0.4 m。由下穿越門檻才產生一次 `buoy.rise`，可從事件讀到該步水深、浮標高度、累積來源扣量。關閉粒子不影響計算。

```json
{"entity_id":"pier","system_id":"dock","source":"valve","sequence":1,"tick":1,
 "kind":"flow","payload":{"cell":0,"rate_m3_s":0.3,"duration_ticks":60}}
```

## 取樣、守恆與失敗診斷

- 一或二個同底同截面直槽，各用一個均勻不可壓控制體積。預設 `density_kg_m3=1000`。槽底 `origin_m` 每步依 `velocity_m_s` 三軸等速移動，兩者預設零向量。液體平移動量依各槽實際質量求和。相對水深由水量除以截面積，`cells[].world_z_m` 另加槽底世界高。每個濕槽按 `samples` 指定的 1 至 32 個等距中點記錄密度與靜水表壓，預設 4 點。增加點數只改變取樣密度。這個模型不含粒子、波浪或負責三維流場的空間格點。
- 正流率扣共用有限源槽，負流率排至外部。達來源或水槽餘量時限流，`duration_ticks` 預設 1，最多 1000000，單系統最多 256 道持續流。依輸入順序分配來源，再結算排水、隔板與溢流。查看 `source_m3`、`source_debit_m3`、`drained_m3`、`overflow_m3` 和 `cells` 可重建各步收支。每格殘差為水量改變加排水和溢流，再減進水與有號隔板流入。相對誤差以步末有效水量計，乾涸步用步前水量。
- 開放槽多出的水從上緣計量排出。`sealed=true` 時，`flow` 可含 `pistons:[{"area_m2":1,"stroke_m":0.001}]`。正行程壓入，負行程回拉，掃過的體積只改變容量一次。活塞由邊界指定，每筆只作用當步。封閉槽逐連通分量檢查容量，缺口超過 10⁻¹² m³ 時拋出 `EXECUTION_FAILED`，提供 `cell`、`component`、`tick` 及 `deficit_m3`。上一完整步保留。有效水量介於零與 10⁻¹² m³ 之間也拒收。
- 加上 `second_level_m` 會建立第二槽。可指定 `partition_system_id` 接收同一步較早系統的 `fracture.break`，或以 `release` 及 `{"anchor":"partition"}` 解開隔板。連通後以水頭差乘 `conductance_m2_s` 求流量，預設 1。線性阻力模型依 `0.001 / viscosity_pa_s` 縮放導流係數，預設動力黏度 0.001 Pa·s。使用隱式歐拉，同一通量在兩槽以相反符號入帳。封閉槽再依兩側容量限制通量。水頭差低於 1 mm 時記首次 `settled_tick`。以 `pressure_residual_pa` 讀取通量換算的壓差與靜水頭差之差。若受封閉容量限制，它包含邊界額外壓差。`transfer_energy_change_j` 只計連通時的重力位能改變。
- `buoy=true` 時以浸入深度、`buoy_area_m2`、`buoy_height_m` 計排水與浮力，並按 `buoy_mass_kg`、重力與臨界阻尼積分。預設水線面積 0.02 m²（不超過槽截面），高度 0.2 m，半浸平衡。記 `external_work_j`、`drag_loss_j`、`stop_impulse_ns`。單向模式的導軌浮標不對液體施加反衝，也不因浮標改變液面。`coupling=two_way` 需另採[固定 U 管導引浮體](M17_COUPLING.md)配置。沒有浮體、要求隔板連通或要求 `ocean=true` 時無法使用雙向模式，回 `CAPABILITY_UNAVAILABLE`。

## 驗收範圍

[驗收腳本](../../scripts/m17_liquid.py) 由共用 M17 執行器呼叫。A05 檢查靜止與等速移動各 600 步、雙活塞失敗、隔離槽體積錯誤互抵、進排水及溢流。A06 檢查雙向拒絕、隔板開放前後的連通分量、沉降時間、壓差殘差和獨立浮標訊號。均勻密度為模型假設，固壁由控制體積邊界保證，這些檢查無法推論粒子高速穿壁、仿射轉移、雙向力矩或 Blender 流體烘焙的表現。
