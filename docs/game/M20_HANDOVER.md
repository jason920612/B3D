# M20 專服排空與檢查點交接

請先看[可攜版操作指南](M20_HANDOVER_PORTABLE.md)。本機管理者可從 `dist/B3D-M20-handover-17b4d51a/` 解開對應平台的 ZIP 或 tar.gz，執行 `b3d-handover`。無須安裝 Python 或取得專案原始碼。管理者從獨立可信管道取得索引 SHA-256，控制器讀取同目錄的本平台 server 包，驗證後解到專屬目錄。沒有更改原八包或發行通道。也可使用 Python 3.11 以上與本專案的[原始碼](../../b3d/m20_handover.py)直接執行。兩種方式皆可管理同版[原生專服](M20_HEADLESS.md)。

## 適用範圍

若要以單一 CLI 管理超過 32 個世界，按工作額度分組啟停並在不同終端續跑，使用[多群組批次](M20_FLEET.md)。需要持續連線及排空交接時，使用以下常駐方式。

每個 `--root` 是一個獨立管理群組，群內所有世界共用權威檢查點，一起交接。單一原生專服的 [game.net.start](../../game/network/module.cpp) 最多開 32 個實例。更多世界使用多個不同資料根並行管理，各有自己的版本、程序和鎖。群內採用預設海島設定與手動推進。管理者應使用私人可寫本機目錄，Linux 請用保留可執行位元的檔案系統。

本機管理入口能拒絕新連線，無法阻止有權限讀取資料根的操作者繞過入口直接呼叫原生專服。請將資料根、服務命令和程序存取權限限制在管理者，勿將這個 CLI 暴露給未授權的玩家。它僅協調經管理入口送入的請求，未接入公網或跨機的流量管理服務。

## 操作範例

在原始碼根目錄執行。環境變數中的索引路徑和信任值由管理者提供。第一次使用請選新目錄。兩個版本的 M15 六欄契約必須完全一致。

```powershell
python -m b3d.m20_handover capabilities
$root = "$HOME\B3D-Service-A"
$service = python -m b3d.m20_handover --root $root start --target island --target control `
  --index $env:B3D_OLD_INDEX --index-sha256 $env:B3D_OLD_PIN | ConvertFrom-Json
if (-not $service.success) { throw $service.error.message }
$old = $service.result.release_id
$generation = $service.result.generation
'{"protocol":"1.0","request_id":"step-1","operation":"game.net.step","targets":["island"],"parameters":{"ticks":3}}' |
  python -m b3d.m20_handover --root $root request
python -m b3d.m20_handover --root $root drain --expected-release-id $old --expected-generation $generation
python -m b3d.m20_handover --root $root switch --expected-release-id $old --expected-generation $generation `
  --index $env:B3D_NEW_INDEX --index-sha256 $env:B3D_NEW_PIN
python -m b3d.m20_handover --root $root inspect
```

- `request` 接受標準輸入的協議 1.0 JSON，支援 `game.net.join/leave/inspect/step` 與 `game.input.submit`。使用原生交握、連線及權威代次。查詢各世界即時進度用 `game.net.inspect`。控制器 `inspect` 的 `ticks` 則是上次啟動、交接、恢復或停機時的紀錄。
- `drain` 拒絕新加入，舊連線仍可操作。可等舊場次結束，或執行 `switch` 由原生停服流程處理待裁決輸入並保存檢查點。並行管理請求遇鎖回 `WAIT_TIMEOUT`。寫入時建議同傳發行 ID 與代次，避免回到同一版本後使用過期指令。
- `switch` 先核對[封裝](../../b3d/m20_server_package.py)與契約。拒絕時仍可用原連線，若取消交接，執行 `python -m b3d.m20_handover --root $root recover` 恢復接收新連線。通過預檢後，先確認舊版已釋放權威鎖且所有世界均已停止，再把檢查點複製到獨立目錄。新版須通過原生檢查點驗證、逐世界交握與進度核對，才原子替換服務指標。切換後客戶端須重新連線，舊代次不能續用。
- 候選啟動失敗時先停候選，確認釋放權威鎖再恢復舊版。若控制器程序中斷，`inspect` 可讀出 `switching`，經 `recover` 捨棄未提交的候選並重啟原版。無法確認鎖已釋放時停止交接，等待原程序結束再重試。保留舊目錄與故障證據，不會回收磁碟空間。
- 停機用 `stop --expected-release-id <目前完整 ID> --expected-generation <目前代次>`。從 `stopped` 執行 `recover` 可重開原服務。管理指令均接在 `--root <目錄>` 之後。

## 實際交接與故障測試

在 Windows x64 與同機 WSL Ubuntu x64 各執行下列兩個腳本。需備妥 `dist` 的 67d3b968、17b4d51a 與[獨立重建](M20_REBUILD.md)的 `.runtime/m20/repro/packages/`。若加上 `--report <新檔案>` 可保存報告。

```text
python -B scripts/check_m20_handover.py
python -B scripts/check_m20_handover_faults.py
```

| 測項 | 兩平台各自結果 |
|---|---|
| [交接](../../scripts/check_m20_handover.py) | 各 31 道 CLI 命令。排空期間拒絕加入，舊連線第三筆輸入裁決成功。3fac6347 → 17b4d51a 後兩世界可見狀態相同，進度仍為 3 和 0。重連後確認已處理至第 3 筆，接續到第 4 步，另一世界仍在第 0 步。錯誤摘要、錯誤交握、舊代次與舊會話均遭拒絕。 |
| [故障復原](../../scripts/check_m20_handover_faults.py) | 17b4d51a → 3fac6347 在候選試啟動後、指標提交前分別注入拒絕及直接結束管理程序。兩種情境均能恢復 17b4d51a，保留第 7 和第 0 步，第一世界續至第 8 步。管理鎖競爭回 WAIT_TIMEOUT。 |
| 不相容版本 | 67d3b968 → 17b4d51a 的 simulation_digest 不符，回 REVISION_CONFLICT，舊連線與權威代次維持，舊版繼續接受輸入並完成第 1 筆裁決。 |

本機報告位於 `.runtime/m20/handover/` 的 `windows.json`、`linux.json`、`faults-windows.json` 及 `faults-linux.json`。這組相容案例中兩個發行 ID 與包摘要不同，同平台專服執行檔逐位元相同。不同執行碼的雙向交接另見[診斷版專服](M20_HANDOVER_COMPAT.md)。尚未驗證跨契約遷移、實體斷電或異機協調。

## 可攜版驗收

兩端均從壓縮檔解開後實測。驗收腳本使用專案以外的臨時工作目錄，移除子程序的 `PYTHONHOME`、`PYTHONPATH` 並停用個人套件目錄。管理器啟動原生子程序前還原動態函式庫搜尋路徑，做法參照 [PyInstaller 子程序說明](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html#launching-external-programs-from-the-frozen-application)。完整摘要見[可攜版結果](M20_HANDOVER_RESULTS.json)。

| 測項 | 每端實測 |
|---|---|
| 交接 | 31 道可攜版命令。雙世界切換保留進度與可見狀態。 |
| 故障 | 23 道可攜版命令，另以 Python 注入一次候選拒絕。候選第一個世界已啟動、第二個尚未啟動時，直接結束可攜版管理程序。恢復後由第 7 步推進到第 8 步，另一世界停在第 0 步。 |
| [原生客戶端](../../scripts/check_m20_handover_peer.py) | 5 道管理命令。測試操作者使用玩家包內 `b3d-client` 於排空前直接加入並提交一筆輸入，切換時原生停服流程完成裁決。重連後已處理序號為 1。前後兩次專服程序的載入清單都未見 Python。這個案例特意使用管理者可讀的私有端點，驗證原生互通。 |

各檢查腳本加上 `--controller <已解壓的執行檔> --report <新報告>`。此次六份報告在 `.runtime/m20/handover/portable/`。由 [彙整腳本](../../scripts/m20_handover_report.py) 核對報告的執行檔摘要與實際包摘要。

## 開發者重建

使用已具備[指定工具版本](../../scripts/requirements-m20-handover.txt)的既有虛擬環境。在 Windows x64 使用 CPython 3.11，Ubuntu x64 使用 CPython 3.14。每個輸出目錄需為新路徑。以下兩條建置指令分別在對應系統執行。若工具安裝在專用目錄，可追加 `--tools <目錄>`。本次 Windows 工具位於 `.runtime/m20/handover-build/windows-tools/`。建置與封裝範例如下。

```text
python -I -B scripts/build_m20_handover.py --output .runtime/m20/handover-build/rebuild/windows
python3 -I -B scripts/build_m20_handover.py --output .runtime/m20/handover-build/rebuild/linux
python -B scripts/package_m20_handover.py .runtime/m20/handover-build/rebuild dist/B3D-M20-handover-rebuild
python -B scripts/m20_handover_report.py dist/B3D-M20-handover-17b4d51a .runtime/m20/handover/portable .runtime/m20/handover/new-summary.json
```

本次建置目錄在 `.runtime/m20/handover-build/final/`。兩端各保留建置器、鎖檔、五個來源模組及可攜版逐檔雜湊。封裝含可取得的 CPython、建置工具及 Linux 動態函式庫授權文件，尚未審核完整第三方散布條件、較舊系統函式庫及獨立乾淨機器。未簽核對外發行。
