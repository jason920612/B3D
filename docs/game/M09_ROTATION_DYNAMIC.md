# 三軸剛體箱與同時接觸

在 `game.physics.configure` 的箱體上指定 `orientation_xyzw` 即啟用三軸旋轉。下例在兩個獨立世界放入相同箱體，只對第一個世界施加偏心衝量。工作區必須使用包含 physics 模組的新建置。

```powershell
$ws = './box-rotation-lab'
python -B -m b3d workspace init lab --path $ws --json
python -B -m b3d schema game physics configure --json
$bodies = '[{"entity_id":"box","mode":"dynamic","mass_kg":3,"shape":{"kind":"box","half_m":[0.5,0.4,0.3]},"orientation_xyzw":[0,0,0,1],"angular_velocity_radps":[0.6,1.1,-0.9]}]'
python -B -m b3d game physics configure alpha beta --bodies $bodies --gravity-mps2 '[0,0,0]' --require-ccd '["box3d"]' --workspace $ws --json
$inputRows = '[{"source":"push","sequence":1,"tick":1,"kind":"impulse","entity_id":"box","point_m":[0.5,0.2,0.1],"impulse_ns":[1,0,0]}]'
python -B -m b3d game physics intent alpha --intents $inputRows --ticks 1 --workspace $ws --json
python -B -m b3d game physics inspect alpha beta --fields '["bodies","energy","stats"]' --workspace $ws --json
```

Windows 已從獨立工作區執行上面的 CLI 流程。讀回兩個實例時，alpha 已到第 1 步，姿態約 (0.005037, 0.011590, −0.011577, 0.999853)，beta 仍在第 0 步、姿態為單位四元數。另以同一個原生宿主重跑既有 tests.test_m9、test_m9_ccd、test_m9_energy、test_m9_query 及 test_m9_solver，共 31 項通過。

## 欄位與相容性

- 四元數依 x、y、z、w 排列，將箱體的主慣量軸轉到世界座標。四維長度與 1 之差最多 10⁻⁶，讀取時正規化。角速度以世界 rad/s 表示。位置是質心，`shape.offset_m` 是從質心到碰撞殼中心的局部向量。指定軸心偏移的動態件須自行提供對應質心的主慣量，預設值按均質居中長方體推算。
- 新增能力可由 configure 回覆的 `capabilities.box3d` 探索。未提供四元數時，維持舊版 `yaw_rad` 狀態與拒絕側向自轉的條件。新欄位與 yaw 互斥，違規回 `INVALID_ARGUMENT`。舊快照按原方式讀取。回復點及歷史查詢都使用同一份姿態。
- 僅支援獨立箱型剛體，包含靜態、運動學及動態。不可與關節、角色或車輛控制器直接綁定，也不可成為控制器可碰撞的對象。缺能力回 `CAPABILITY_UNAVAILABLE`。可用雙向遮罩隔離控制器與箱體。查詢箱體探針可用 yaw 或相同的四元數指定初始姿態，再沿[指定世界軸掃掠](M09_ROTATION.md)。

## 數值設計與失敗語意

[旋轉積分器](../../game/physics/rotation.hpp)以世界角動量 L 及局部對角主慣量 I 計算。令 R 是姿態，局部角動量 m₀ = RᵀL。偏心衝量 J 在距離向量 r 處改變角動量 r × J，求解器將其乘以 R I⁻¹ Rᵀ 得到角速度增量。轉動動能用 ω·L/2 計算。舊版偏航約束的反作用偶矩不會記入三軸箱。

主軸旋轉和運動學指定角速度使用恆角速正弦、餘弦。非主軸的無外力矩區間使用隱式中點法，解 m = m₀ + t/2 (m × I⁻¹m)。將姿態右乘正規化四元數 [t I⁻¹m/2, 1]。此 Cayley 旋轉將末態局部動量 2m − m₀ 映回 m₀。叉積與 m 及 I⁻¹m 正交，在精確運算下同時保留世界角動量與轉動動能。

[連續碰撞](../../game/physics/ccd.cpp)於每次時間二分及實際提交時都使用上述同一個時間函數。設 W = |L|/min(I)，[固定步進](../../game/physics/solver.cpp)將時間切到 tW ≤ 0.004。由中點方程微分，在 tW ≤ 0.01 時隱式 Jacobian 逆的範數不超過 1/(1 − tW)。因此 |m′| ≤ 0.51 W |m₀|、|m″| ≤ 1.04 W² |m₀|。正規化四元數 q 滿足 |q′| ≤ 0.6 W、|q″| ≤ 2 W²。距質心 Rₘ 以內的點，速度界用 2 W Rₘ，加速度界用 6 W² Rₘ，兩端投影按該界乘時間跨度平方除以八外擴。只要不能確認無命中就繼續細分或拒絕。旋轉感測器的反向掃掠沿原時間函數倒序取樣。

同一世界共用最嚴格的微段長度，遠處異形旋轉箱也可能增加其他物件的計算成本或改變其取樣細分。微段額外切分次數記在 `stats.free_top_splits`。每個 tick 最多 4,096 次切分，中點迭代上限 16，耗盡回 `EXECUTION_FAILED`、`PHYSICS_UNRESOLVED` 及 `ROTATION_BUDGET`。碰撞括區另受既有 budget 限制。失敗不提交該實例的新狀態或事件。多門同時命中時於最早時刻重新確認所有接觸對，再共同迭代法向與摩擦衝量。箱對箱以共同接觸區內的裁切稜中點平均為代表點，每對仍只有一個代表點。

[原生驗收](M09_ROTATION_DYNAMIC_TEST.md)記錄非主軸旋轉、偏心衝量、雙門共同碰撞及回復行為。
