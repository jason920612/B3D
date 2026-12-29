# B3D 專服交接工具

本機 x64 預覽。完整解壓後保留 `_internal`、`licenses`、`build.json` 和相依版本清單。無須安裝 Python、Blender 或下載開發專案。本工具不包含遊戲、伺服器或公開更新服務。

請預備管理者已核可的 `index.json`、同一資料夾中的原始伺服器壓縮檔，以及經獨立可信管道取得的索引 SHA-256。切換要另備相容版本的同一組檔案及摘要。適用 Windows x64 及 Linux x64。Linux 以 Ubuntu 環境建置，尚未驗證其他系統函式庫版本。使用可保留執行權限的本機磁碟。未簽核外部發行。

## 啟動與操作

在解壓後的 `b3d-handover` 目錄中執行 `.\b3d-handover.exe capabilities` 或 `./b3d-handover capabilities`。用 `--help` 查閱各指令。以下為 Windows PowerShell 範例，請事先設定環境變數並選新目錄。Linux 使用相同選項。

```powershell
$service = "$HOME\B3D-Service-A"
$ctl = ".\b3d-handover.exe"
$started = & $ctl --root $service start --target island --target control `
    --index $env:B3D_OLD_INDEX --index-sha256 $env:B3D_OLD_PIN | ConvertFrom-Json
if (-not $started.success) { throw $started.error.message }
$id = $started.result.release_id
$gen = $started.result.generation
'{"protocol":"1.0","request_id":"east-1","operation":"game.net.step","targets":["island"],"parameters":{"ticks":3}}' |
    & $ctl --root $service request
& $ctl --root $service inspect
```

每個 `--root` 有專屬程序和權威檢查點，同一組最多 32 個實例。可用不同資料根並行管理更多組。這個預覽採用預設海島設定與手動推進。透過 `request` 送入協議 1.0 JSON，支援 `game.net.join`、`game.net.leave`、`game.net.inspect`、`game.net.step` 及 `game.input.submit`。即時世界進度請查詢 `game.net.inspect`。管理指令 `inspect` 回傳最近一次啟動、切換、恢復或停機時的進度。

## 排空、交接與恢復

```powershell
& $ctl --root $service drain --expected-release-id $id --expected-generation $gen
if ($LASTEXITCODE -ne 0) { throw "Drain failed" }
& $ctl --root $service switch --expected-release-id $id --expected-generation $gen `
    --index $env:B3D_NEW_INDEX --index-sha256 $env:B3D_NEW_PIN
& $ctl --root $service inspect
```

1. `drain` 後管理入口拒絕新加入。現有場次仍可操作。選擇 `switch` 時，舊版處理待裁決輸入並停止，交接同一組的全部世界。新版從獨立副本啟動，確認進度和 M15 六欄契約後切換版本。玩家須重連。
2. 不相容時保留舊版。例子為 67d3b968 與 17b4d51a 的模擬摘要不同，無法直接交接。若要解除排空或回復未提交的切換，請執行 `& $ctl --root $service recover`。回復時必須等候選權威鎖釋放才能重開舊版。請保留資料根和所有歷史版本，本工具不自動清理磁碟。
3. `WAIT_TIMEOUT` 表示目前忙碌或排空中。先執行 `inspect` 查詢。若回報 `REVISION_CONFLICT`，請核對版本、代次及連線狀態。切勿強制覆蓋檢查點。
4. 停機前用 `inspect` 取得最新的完整 `release_id` 與 `generation`，再執行下列命令。停機後可用 `recover` 重開。

```powershell
$state = & $ctl --root $service inspect | ConvertFrom-Json
if (-not $state.success) { throw $state.error.message }
& $ctl --root $service stop --expected-release-id $state.result.release_id --expected-generation $state.result.generation
```

管理入口只適用於本機受信任的管理者。請將專服資料根限制為私人可寫，避免其他程序直接使用該目錄。能直接存取原生伺服器的操作者可繞過管理入口。此工具未涵蓋跨機協調、跨契約存檔遷移或實體斷電。成功交接案例的兩個相容發行版本使用相同專服執行碼。
