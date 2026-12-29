# M17 編輯器交付包重驗

這項驗收的輸入是已核可的發行索引摘要、同目錄的 Windows 和 Linux 編輯器包。檢查目標涵蓋包內原生宿主、包內 Python 命令與多人共用同一工具時的實例隔離。玩家視窗與硬體加速需另行驗證。

## Breakwater 實測

候選 `0816f1cf` 的[兩端摘要](M17_PACKAGE.json)記錄封裝、執行檔和驗收輸出。索引 SHA-256 為 `7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879`。Windows 10.0.26200 和同機 WSL2 Ubuntu 各在全新編輯器目錄執行，均通過以下項目。

| 案例 | 兩端分別取得的結果 |
|---|---|
| A01–A08 | CPU 和 audit 各完成八項原生案例。A07 兩個實例 120 步權威摘要和事件順序一致。A08 最大髮根偏差為 0 m |
| 碎片 | 兩種設定各通過自由飛行、分離再接觸、牆碰撞、支撐、固定件靠牆、箱體及錯誤拒絕七組檢查 |
| 四面體 | 1 m 護舷均壓後最大總體積偏差 0.2069%，卸載十秒後高度 0.9999999985 m。另測 8 點及 27 點偏載 |
| 雙向浮體 | 600 步受力案例中，最大交換衝量殘差 2.04 × 10⁻¹⁴ N·s，力矩衝量殘差 5.03 × 10⁻¹⁴ N·m·s。水量差 0 m³ |
| 包內命令 | 每端 27 次程序呼叫，含一次包內解析核對。兩實例外載分別為 80 N 與 0 N，回復後重播相符。偏載第 30 步與原生直接呼叫一致，碎片初貼為 `contact.persist` |

本輪原始證據在 `.runtime/m20/breakwater/m17-short-windows/` 和 `.runtime/m20/breakwater/m17-linux/`。Windows 前三次通過功能檢查後，在暫存目錄清理遇到執行檔占用或目錄非空。原生宿主閒置五秒後離開，系統暫存路徑下個別檔名長達 276 字元。驗收腳本改用專案內短路徑並等宿主退出，再從新包副本重跑成功。最終測試目錄已自動清理，沒有遺留宿主。先前三次的臨時副本另保留，未納入通過結果。

## 重現方式

在專案根執行[封裝驗收腳本](../../scripts/m17_package.py)，需要宿主 Python 3.11 以上。Windows 編輯器自帶 CLI 直譯器，Linux 編輯器使用系統 Python。Windows 測試用的專案 `.runtime` 絕對路徑長度限 22 字元。以下 PowerShell 命令假設 Windows 和 WSL 的工作目錄都是本專案，兩邊各自選用新的輸出目錄。先從可信的獨立來源取得索引 SHA-256 並設定 `B3D_INDEX_SHA256`。

```powershell
$base = ".runtime/m20/breakwater"
$index = "$base/packages/index.json"
$pin = $env:B3D_INDEX_SHA256
$run = "$base/repeat-$([guid]::NewGuid().ToString('N'))"
python -B scripts/m17_package.py $index --index-sha256 $pin --output "$run/m17-windows"
wsl -d Ubuntu --exec python3 -B scripts/m17_package.py $index --index-sha256 $pin --output "$run/m17-linux"
python -B scripts/m17_package.py $index --index-sha256 $pin --summarize "$run/m17-windows" "$run/m17-linux" --output "$run/m17-summary.json"
```

每次從全新的私人暫存目錄開始，先比對索引身分、編輯器包、權限和逐檔清單。另開新工作空間存放各次測試的權威資料。執行後重新核對原封產品目錄與壓縮檔，再移除暫存副本。輸出保留請求、逐步紀錄、CLI 結果、原始驗收報告和逐檔 SHA-256。彙總時會重新核對兩份輸出的來源身分及原封產品，若指定既有摘要則只比對。

## 覆蓋範圍

- [原生驗收](../../scripts/m17_accept.py)在 `cpu` 和 `audit` 兩種設定各跑一次 [A01–A08](M17_RESULTS.md)、[雙向浮體](M17_COUPLING.md)和[四面體護舷](M17_FENDER.md)。另跑[碎片自由飛行](M17_DEBRIS.md)及分離後再接觸。兩種設定共用核心，`audit` 進行隔離重算。
- 使用編輯器目錄中的 `b3d` 解析五個 `game.effects` 指令的公開範例，核對解析結果與協議請求。透過不同 CLI 程序建立五個實例，執行範例、確認重播與拒絕兩種無效參數。另檢查雙柱只對其中一局施力、重送去重和兩局還原，驗明護舷偏載第 30 步摘要與原生呼叫一致，檢查碎片初貼時的實際接觸事件和法向衝量。
- A07 原生案例以已知位置回放碼頭支線，A08 從髮束、旗布和雨滴的逐步資料量測。兩者均不開啟玩家視窗。兩端分別在自身建置上判定可重播性，沒有假設不同編譯器必須產生相同浮點位元序列。
