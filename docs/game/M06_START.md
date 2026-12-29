# M6　用同一份存檔比較兩條時間線

這份範例讓兩個無視窗世界同時存在，只推進其中一個。在第 60 步存檔，接著改動一次輸入，找出第幾步開始分歧，再只換掉其中一條時間線的原生模組。整個流程使用內建的 `counter` 世界，無須啟動 Blender 或圖形裝置。此階段尚無 3D 畫面或物理求解器。

## 從原始碼建置

在 Windows x64 安裝 Visual Studio 2022 Build Tools 的 C++ 桌面開發工具與 Windows SDK，並將 CMake 3.25 以上和 Ninja 加入 PATH。從本專案根目錄開啟 PowerShell 7。原生範例只需要建置後的執行檔、配套 DLL 與 PowerShell，使用 `b3d.cmd` 時另需 Python。

```powershell
.\scripts\build_m6.ps1
$game = '.\.runtime\m6\build\b3d-game.exe'
& $game --registry
```

[建置腳本](../../scripts/build_m6.ps1) 預設建立 Release 版，工具鏈和產物資訊記錄於 `.runtime\m6\build\build-manifest.json`。讓 `b3d_counter_*.dll` 留在執行檔旁。重新編譯前先等舊宿主閒置退出。M5 發行包沒有這組命令。

## 一次重現整段旅程

```powershell
.\examples\game\counter.ps1
```

[示範腳本](../../examples/game/counter.ps1) 預設直接呼叫原生執行檔。每次執行都在 `.runtime\m6\examples\` 下建立新目錄，最後輸出 JSON，保留目錄、存檔與三個實例 ID。任一核對失敗即停止。加上 `-UseB3D` 可透過工作空間與 `b3d.cmd execute --stdin` 重做同一流程。

| 觀察點 | 預期結果 | 原因 |
|---|---|---|
| `untouched_tick` | 0 | 同批建立的 harbor 沒有接到步進命令 |
| `replay_passed` | true | 從第 60 步存檔重播 coast 的後續輸入，每步摘要相符 |
| `first_divergence` | tick 73，原線 80，副本 73 | 原線在第 73 步多加 7，副本略過該輸入 |
| `counters_at_120` | 127、120 | 兩條時間線仍各自每步加 1 |
| `counters_at_121` | 128、122 | 只將副本換成每步加 2 的 `counter.v2` |

## 用 B3D CLI 接手

下列操作從示範回覆取得目標，先檢查原線及副本，再查看副本的模組。其他終端可使用相同的工作空間路徑與 ID 接手。

```powershell
.\b3d.cmd schema game runtime inspect --json
$run = .\examples\game\counter.ps1 -UseB3D | ConvertFrom-Json
$ws = $run.workspace
$a = $run.original_id
$b = $run.fork_id
.\b3d.cmd game runtime inspect --workspace $ws --target $a --target $b --json
.\b3d.cmd game module inspect --workspace $ws --target $b --json
```

用第 60 步的存檔重新檢查第 73 步差異。重播讀取紀錄，不推進任何實例。

```powershell
$snap = $run.snapshot_id
$diff = .\b3d.cmd game replay verify --workspace $ws --target $snap --instance-id $a --compare-instance-id $b --end-tick 120 --json | ConvertFrom-Json
if (!$diff.success) { throw $diff.error.message }
$diff.result.items[0].first_divergence
```

試著將副本調回原本的模組。先查看計畫，再把該實例的計畫 ID 交給 `apply`。若規劃期間已有其他人推進副本，重新檢視狀態並產生新計畫。

```powershell
$plan = .\b3d.cmd game module plan --workspace $ws --target $b --candidate counter.v1 --json | ConvertFrom-Json
if (!$plan.success) { throw $plan.error.message }
$planId = $plan.result.items[0].plan_id
.\b3d.cmd game module apply --workspace $ws --target $b --plan-id $planId --json
.\b3d.cmd game runtime step --workspace $ws --target $b --expected-tick 121 --ticks 1 --json
```

副本在第 122 步應為 123。切換模組只改變後續計算，已發生的差異仍在。若再次提交相同的第 121 步預期值，會得到 `REVISION_CONFLICT`。先用 `game runtime inspect` 確認目前步數。

## 只用原生執行檔

從 [create.json](../../examples/game/create.json) 建立兩個獨立實例。原生用戶端每次讀取一行 UTF-8 JSON，輸出一份 [協議 1.0](../COMMAND_PROTOCOL.md) 回覆。範例在每一則請求中明確指定目標，依 ID 選取 coast。

```powershell
$game = '.\.runtime\m6\build\b3d-game.exe'
$data = Join-Path '.\.runtime\m6\examples' ([guid]::NewGuid().ToString('N'))
$created = Get-Content .\examples\game\create.json -Raw | & $game --root $data | ConvertFrom-Json
if (!$created.success) { throw $created.error.message }
$id = ($created.result.items | Where-Object target -eq 'coast').instance_id
@{
    protocol = '1.0'
    request_id = 'coast-step'
    operation = 'game.runtime.step'
    targets = @($id)
    parameters = @{ expected_tick = 0; ticks = 60 }
} | ConvertTo-Json -Compress -Depth 8 | & $game --root $data
```

預期 `result.items[0].tick` 與 `counter` 皆為 60。重新開啟終端時保留相同的 `--root` 和實例 ID。直接呼叫原生端時，分開的工作空間和分支應使用不同資料目錄。透過 `b3d.cmd` 時工作空間會代管這層隔離。

## 判讀結果

- 要依單調時鐘分配步數，對 `game runtime step` 加上 `--realtime --catchup-budget 4`。仍須指定 `--expected-tick` 與 `--ticks`。從結果的 `realtime.lag_ticks` 查看欠步，兩次命令之間暫停計時。一般批次步進無需等待真實秒數。

- `game.snapshot.save` 以實例為目標，`game.snapshot.restore` 以存檔為目標並回傳新的實例。固定存檔保留分岔點，逐步驗證還需要完整的後續歷史。長時間線在建立時可設定 `history_limit`。
- `game.replay.verify` 的封包 `success` 代表比較完成。是否一致看項目內的 `passed`。指定 `compare_instance_id` 可用另一實例的記錄，從 `first_divergence` 找出第一次偏差。
- 多目標部分成功時查看 `error.details.items`，只重試失敗項目。要安全重送同一次變更，第一次提交時就設定 `options.idempotency_key` 並沿用相同請求內容。

進一步閱讀 [M6 驗收條件](M06.md)、[模組與版本](MODULES.md) 和 [原生驗收腳本](../../scripts/verify_m6.py)。
