# M17-A04　四面體護舷

以 `game.effects.configure` 的 `type=soft` 和 `model=tetra` 選用。CPU 在每個節點分別解三軸運動，底面固定高度、可沿水平方向滑動。壓板只控制頂面節點的高度。卸載後頂面也恢復自由運動。未指定 `model` 時仍使用原有的[單軸模型](M17_DEFORM.md)。

## 操作

先按[原生效果操作](M17_START.md)建立工作空間與一個尚未配置效果的新實例。以下 PowerShell 7 範例沿用 `$ws` 和 `$id`，需要包含新版 effects 模組的宿主。先用兩秒從一公尺緩壓到 0.8 公尺，再放開十秒。

```powershell
python -m b3d game effects configure $id --tick 0 --systems '[{"type":"soft","model":"tetra","system_id":"fender"}]' --workspace $ws --json
python -m b3d game effects trigger $id --system-id fender --entity-id fender --source test --tick 1 --sequence 1 --kind load --payload '{"height":0.8,"duration":120}' --workspace $ws --json
python -m b3d game effects trigger $id --system-id fender --entity-id fender --source test --tick 121 --sequence 2 --kind release --payload '{}' --workspace $ws --json
python -m b3d game effects step $id --steps 720 --workspace $ws --json
python -m b3d game effects inspect $id --system-id fender --tick 120 --fields '["height","width","load_force","volume","min_signed_volume","vertices"]' --workspace $ws --json
python -m b3d game effects inspect $id --system-id fender --tick 720 --fields '["height","volume","energy_residual"]' --workspace $ws --json
```

以另一實例測偏載。將第一個 `load` 的 `payload` 改為 `{"node":7,"force":[0,0,-20],"duration":30}`，不必另送 `release`。節點力在指定步數後自動停用，壓板則保持目標高度直至釋放。每個系統同時只有一種驅動，新驅動取代原驅動。

| 參數 | 預設 | 限制及單位 |
|---|---:|---|
| `side` | 1 | 0.1–5 m，靜止立方體邊長 |
| `origin` | [0,0,0] | 底面中心，m |
| `subdivisions` | 1 | 每方向 1 或 2 格，共 8 或 27 個節點、6 或 48 個四面體 |
| `density` | 30 | 1–10,000 kg/m³，每單元質量平均分給四頂點 |
| `shear_pa` | 400 | 10–100,000 Pa，偏應變模量 |
| `bulk_pa` | 50,000 | 1,000–1,000,000 Pa，體積模量 |
| `damping` | 100 | 0–10,000 kg/s，對各節點按質量比例分攤的外部黏滯阻尼 |
| `substeps` | 8 | 每步 1–64 個基礎子步，可再二分 |

節點索引從零開始，X 最快、Z 最慢。頂面節點分別為 4–7 和 18–26。偏載指定一個頂面 `node` 和世界座標系的三分量 `force`，單位 N，單分量絕對值上限 10⁶。高度 `height` 以底面為基準，允許 0.11–2 倍邊長。兩種驅動的 `duration` 均以固定步計，預設 1，上限 1,000,000。支座不限制水平漂移，持續側向施力時物體可以整體移動。輸入只接受生成的正向拓撲。指定退化或反向單元會回覆 `INVALID_ARGUMENT`，指定其他正向拓撲或其他求解器則回覆 `CAPABILITY_UNAVAILABLE`。

## 運動及能量

[實作](../../game/effects/fender.cpp)使用 `discrete_gradient`。每個四面體由當前邊矩陣與靜止邊矩陣的逆計算變形梯度 F。令 J 為 F 的行列式、E 為 Green 應變、V₀ 為該單元靜止體積。每格的儲能為 V₀ 乘以下式。

```text
μ ‖dev(E)‖² + K (J − 1)² / 2
```

體積項的離散梯度採兩端 J 的算術平均，餘因子矩陣沿線性位置軌跡以辛普森公式積分。形狀項使用中點 F 乘以兩端偏應變之和。每個子步迭代中點速度，以節點內力、外載與阻尼聯立更新。若無法收斂，或線性位置軌跡的三次行列式在端點或內部極值不再為正，原子步拆成兩半重試。最多再分六層，超出回覆 `EXECUTION_FAILED`，每步超過 512 次嘗試回覆 `RESOURCE_EXHAUSTED`。兩種情況都不發布失敗批次。

`height` 為頂面平均高度，`width` 為 X 方向外包寬度，`volume` 為步末體積。`min_signed_volume` 及 `max_relative_volume_error` 記錄該步所有已接受子步的最小單元有號體積與最大單元相對體積偏差。`accepted_substeps` 只計成功子步。`load_force` 為外載或壓板反力對物體的平均 Z 分量，壓縮為負。`support_impulse` 為底面支座衝量。

`work` 為本步外功。壓板法向功將節點慣性項依動能差計入，內力與阻尼項取反力乘以實際位移。`dissipation` 獨立累積各節點黏滯力耗散，`energy_residual` 為動能及儲能變化加耗散再減外功。此模型沒有布料自碰撞、與其他物件的接觸反力或任意匯入網格。極端輸入仍可能達到步分割上限。

## 本機驗收

Windows x64、MSVC 19.44、Release、無視窗宿主，1/60 秒固定步。執行[獨立核對腳本](../../scripts/m17_fender.py)可從逐幀頂點、速度和網格重算質量、能量、體積與軸向衝量。另用 Python CLI 跑至偏載第 30 步，摘要與原生請求一致。

```powershell
.\scripts\build_game.ps1 -Headless -Modules physics,effects -BuildDir .runtime/m17/fender-build -Target b3d-game -Jobs 2
python -B scripts/m17_fender.py --exe .runtime/m17/fender-build/b3d-game.exe
```

[報告與力位移曲線](M17_FENDER.json)的 SHA-256 為 `4185aa55c4f0e676d74cd8ce4f66e131d9fc00412e8adba317c937dea26a3ef9`。本機完整軌跡位於 `.runtime/m17/fender-dc5b7c448fa643a2af27904477a284e8/cpu/`。

| 輸入 | 步數 | 最大總體積偏差 | 最大單元相對偏差 | 最小有號體積 | 觀察 |
|---|---:|---:|---:|---:|---|
| 8 點均壓 | 720 | 0.20687% | 0.23679% | 0.166272 m³ | 第 120 步 0.8 m，外力 −263.43 N，卸載十秒後 0.99999999846 m |
| 8 點偏載 | 60 | 0.02091% | 0.06756% | 0.166554 m³ | 頂面最大高低差 54.925 mm |
| 27 點偏載 | 60 | 0.02513% | 0.47879% | 0.020734 m³ | 頂面最大高低差 80.825 mm |

均壓過程外功 26.17658478955 J，耗散 26.17658478894 J，最大累積能量殘差 6.294 × 10⁻¹⁰ J，軸向衝量最大誤差 9.54 × 10⁻¹² N·s。兩種偏載對頂角分別施加 −20 N 共 30 步，觀察到不同細分網格的頂面高低差有明顯差距，尚未證明網格收斂。均壓從第 120 步、兩個偏載從第 15 步還原，總計 690 步的狀態與事件逐步相同。重複索引、反向單元、非預設拓撲和 −10⁶ N 過載均遭拒絕，先前已提交的版本及狀態保持不變。

另以同一執行檔執行 `scripts/m17_deform.py` 的原有 A03 與 A04 案例。邊掃掠、帆布、兩種單軸求解器各 8 及 16 子步均通過。報告位於 `.runtime/m17/legacy-fender-7df19fcf54e94e2b8d3155c79a83aec6/report.json`。
