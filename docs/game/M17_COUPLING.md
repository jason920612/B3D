# M17-A06　導引浮體與水柱雙向交換

在固定 U 管左柱放置垂直導引的密合浮標，右柱保留自由水面。向上施力會讓左柱上升，右柱下降，兩柱流體慣性、重力和彎頭阻力共同決定浮標加速度。原本的單向直槽和隔板破裂案例仍走原有求解路徑。這項功能需要含 [column.cpp](../../game/effects/column.cpp) 的 effects 建置。Tide 原封產品未包含此變更。

## 從 CLI 建立兩個實例

先在[已初始化的工作空間](M17_START.md)指定 `$ws`，確認宿主已建置 effects 模組。以下指令適用 PowerShell 7。建立兩局相同的自由振盪，只在第一局加入 80 N 向上載荷。第二局仍會自然振盪，可直接比對兩局的速度、水位和交換量。

```powershell
.\b3d.cmd schema game.effects.configure --json
$r = .\b3d.cmd game runtime create left right --fixture counter --workspace $ws --json | ConvertFrom-Json
$ids = @($r.result.items.instance_id)
$tank = '[{"type":"liquid","system_id":"tank","coupling":"two_way","buoy":true,"level_m":0.575,"buoy_z_m":0.425,"buoy_height_m":0.3,"buoy_mass_kg":50}]'
.\b3d.cmd game effects configure @ids --systems $tank --tick 0 --workspace $ws --json
.\b3d.cmd game effects trigger $ids[0] --entity-id tank --system-id tank --source test --sequence 1 --tick 1 --kind load --payload '{"force_z_n":80}' --workspace $ws --json
.\b3d.cmd game effects step @ids --steps 1 --workspace $ws --json
.\b3d.cmd game effects inspect @ids --system-id tank --fields '["exchange","level_m","buoy_z_m"]' --workspace $ws --json
.\b3d.cmd game effects restore @ids --tick 0 --workspace $ws --json
.\b3d.cmd game effects step @ids --steps 1 --workspace $ws --json
```

每個 `load` 只作用於指定步。相同來源、序號、內容重送一次仍只計一筆，還原後重新排程。第二局第一步的浮標速度約為 0.00742262425 m/s，界面衝量約為 8.54613121 N·s。

| 參數 | 預設與限制 |
|---|---|
| `coupling`、`buoy` | 預設 `one_way`。雙向必須明列 `two_way` 和 `true`。 |
| `area_m2`、`buoy_area_m2` | 兩柱總截面預設 1 m²。浮標與每柱截面相同，均為總面積一半。 |
| `level_m`、`height_m` | 右水柱初高預設 0.6 m，槽緣預設 1 m。 |
| `buoy_height_m`、`buoy_mass_kg` | 預設高 0.4 m，質量等於半個浮標體積的水質量。 |
| `buoy_z_m`、`buoy_v_m_s` | 左柱浮標底面高度預設為靜力平衡位置，初速預設 0。Z 軸向上。 |
| `column_spacing_m`、`origin_m` | 兩柱沿 X 相距 1 m，世界座標槽底中心預設 [0,0,0]。 |
| `density_kg_m3`、`bend_damping_ns_m` | 預設密度 1,000 kg/m³，彎頭線性阻力係數預設 0 N·s/m。 |
| `signal_z_m` | 浮標底面由下向上穿過門檻時發出 `buoy.rise`，預設 0.35 m。 |

此模型只允許部分浸沒。密閉槽、移動槽、進排水、額外隔板、三維流場及任意方向剛體不在支援範圍。要求不相容能力時回傳 `CAPABILITY_UNAVAILABLE`。步進若發生離水、全浸沒、觸底、溢流、負表壓或收支超差，回傳 `EXECUTION_FAILED`，附系統、群組、步數、限制與殘差。同一筆操作中的過渡狀態不提交。

## 物理模型與核對

等截面不可壓液柱的基礎振盪模型參考 [MIT 8.01 的 U 管案例](https://web.mit.edu/8.01t/www/mitxmaterials/Presentations/Presentation_W08D2.pdf#page=13)。以下為本專案的導引浮體擴充。忽略彎管本體的儲水量，彎頭只改向與耗散。以世界座標原點記力矩，勢能零位在槽底。每步 1/60 秒。

令左柱高度為 z，右柱高度為 H，兩柱截面各 a，水密度 ρ，水量 V = a(z + H)，水質量 M = ρV，浮體質量 m。左柱速度 v 也是浮體速度，右柱為 −v。以下星號代表步的算術中點，D 是速度增量除以步長，c 是阻力係數，F 是外載。

```text
(m + M) D = ρag(H* − z*) − mg − c v* + F
Δz = v* Δt          ΔH = −Δz
pR = ρH*(g − D)     pL = pR − c v* / a
浮體界面合力 = a[pL − ρz*(g + D)]
左、右底部支承力 = a pL + ρa(v*)², a pR + ρa(v*)²
```

先同時解出中點速度、壓力與流量。再從浮體的動量變化扣除重力與外載，由兩柱動量變化另外扣除水重及支承，核對兩側交換衝量之和。支承計入彎頭的改向通量。兩柱分別按各自軸心的世界座標計算位置向量與衝量的外積。核對[能量帳](research/ENERGY.md)時包含兩柱勢能 ρag(z²+H²)/2、水體動能 Mv²/2、浮標質心勢能與動能，另扣外功 FΔz 並加回耗散 c(v*)²Δt。

`cells` 回報兩柱各自的水量、流入量、局部高度與世界座標。頂層 `momentum_kg_m_s`、`angular_momentum_kg_m2_s` 只計液體。`exchange` 記錄本步載荷、界面合力、底部表壓、支承力、兩側交換衝量、角衝量、外功與耗散。頂層 `external_work_j`、`drag_loss_j` 為累計值。兩側垂直衝量以有號純量表示，角衝量是 XYZ 向量。

## 本機驗收

```powershell
$build = '.runtime/m17/coupling-build'
.\scripts\build_game.ps1 -Headless -Modules effects -BuildDir $build -Target b3d-game -Jobs 2
python -B scripts/m17_accept.py --exe "$build/b3d-game.exe" --only coupling liquid
python -B scripts/m17_coupling.py --exe "$build/b3d-game.exe"
```

[驗收程式](../../scripts/m17_coupling.py)在 Windows x64 上使用原生宿主 `afdd184de5b71213cc2551f0a741d10d05f9b5d08d2e7bc588197598df97866b`。cpu 與 audit 各 1,300 步，包括 60 步靜平衡、600 步無阻尼振盪、40 步改動力臂及原點、600 步帶耗散與正負外力的振盪。逐步核對兩柱體積、支承與動量，另從離散振盪解核對位置。兩組均通過還原及重播。audit 仍使用同一個核心。

| 驗收量 | 結果 |
|---|---:|
| 最大交換衝量殘差 | 3.91 × 10⁻¹⁴ N·s |
| 最大角衝量殘差 | 9.27 × 10⁻¹⁴ N·m·s |
| 最大角衝量交換 | 19.5069 N·m·s |
| 最大水量偏差 | 0 m³ |
| 計入耗散和外功的最大能量偏差 | 4.55 × 10⁻¹³ J |
| 無阻尼與離散解最大位置差 | 8.89 × 10⁻¹⁶ m |

帶阻尼案例的累計外功為 0.044574 J，耗散為 2.568596 J。要求密閉槽時拒絕配置，另一負例在第 7 步超出部分浸沒條件，整批失敗，原版本不變。公開 CLI 另作兩實例的八次呼叫，重送外載沒有重複施力，重播後各自的摘要皆與原先一致。

原始報告位於 `.runtime/m17/coupling-01/report.json`，SHA-256 為 `456337631301193902aee4e8e9362153fc0e2a5d5456487067f69d0a5b694165`。單向直槽、雙活塞及破裂隔板回歸結果見 `.runtime/m17/one-way-regression-01/report.json`。CLI 輸入及輸出見 `.runtime/m17/coupling-cli-24b6343073184682ac27c3275e631779/coupling-cli.json`。
