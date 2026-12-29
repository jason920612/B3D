# Seawall 升級 Headland 的玩家存檔與回退

Windows x64 與 WSL2 Ubuntu x64 均通過原封可攜更新器的在機測試。使用 Seawall 的原生安裝器實裝兩版玩家。兩平台各自的安裝器位元組在這兩版相同，玩家執行檔均已改變。兩版連線用的 `simulation_digest` 不同，連線時需同步升級伺服器和玩家。

[M20_HEADLAND_UPDATE.json](M20_HEADLAND_UPDATE.json) 列出每一版及平台的索引、實裝檔案與回退核對值。測試索引 SHA-256 如下。

| 對象 | SHA-256 |
|---|---|
| Seawall | `d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923` |
| Headland | `8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975` |
| 可攜更新器 manifest | `e34c801ac91036e20a48557edfafecddc6e8e381c285e042ba76075cafe3ee87` |

## 全量更新與連線中斷

每平台 20 個命令。使用本機 TLS 1.3 測試站與臨時信任資料，在第 300 步取得保險絲後存下 `island.save.2`。預算只給 1 byte 時回報 `RESOURCE_EXHAUSTED`，主簽章無效時回報 `PERMISSION_DENIED`，收到 65,536 bytes 後中斷時回報 `EXECUTION_FAILED`。每次失敗後仍由舊版離線讀檔。相同命令重試成功。由於首段尚未完整驗證，兩平台都從第 0 byte 重取，重用量為 0。新版續玩另存，離線回退保留兩份存檔。

## 差分更新與行駛中的存檔

另以本機 HTTP 與獨立臨時 TUF 金鑰測試，未對外部署。每平台 3 個獨立安裝目錄，各 16 個命令。主簽章無效時均拒絕更新，目標請求為 0。基底有效時只取一份差分，重建後驗證完整目標。基底缺失及等長損壞時皆以 `source_unavailable` 退回完整下載。表中為目標內容大小，未含中繼資料或 HTTP 開銷。

| 平台 | 完整包 bytes | 差分 bytes | 節省 bytes | 完整下載分段數 |
|---|---:|---:|---:|---:|
| Windows x64 | 3,864,616 | 3,269,860 | 594,756 | 1 |
| Linux x64 | 5,602,334 | 5,150,749 | 451,585 | 2 |

第 1,400 步的舊版駕駛位於 (333.786, 32, 0) m。用同一檔案在兩版各推進一步，位置均為 (334.085, 32, 0) m，速度 17.962 m/s。駕駛仍是 p1，持有一枚保險絲，獎勵為 0。Headland 實際載入 `island.relight.v1` 地圖，內容摘要為 `e3f438c2f8c1de12fa8ad3a17ddcb5402128d4ca113cbf39b5d3e899cbadf261`。新版另存第 1,401 步，回退後用 Seawall 分別接續兩份中途檔。兩平台全部情境都能在第 5,207 步回港，獲一次獎勵，與 Headland 完成時的遊戲狀態摘要相同。此案例涵蓋道路中心的行駛狀態，未驗證任意舊座標落在新建築內的情形。

## 重現

在儲存庫根目錄執行。兩版需有 `.runtime/m20/<版本>/packages` 與已解包的 `離線 測試/<平台>/player`。使用已安裝專案 TUF 測試相依套件的原生 Python，兩平台各執行一次。保留全新的輸出目錄，圖形比對需用 Windows 匯出的原始存檔與差分報告。

```powershell
$dir = ".runtime/m20/headland-rerun"
New-Item -ItemType Directory -Path $dir -ErrorAction Stop
$kit = ".runtime/m20/delta-portable-5190ee4c/archives"
$target = "8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975"
$full = @(
  '-B','scripts/m20_update_save_check.py','--previous','seawall','--current','headland',
  '--bundle',$kit,'--installer-source','previous','--rollback',
  '--previous-index-sha256','d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923',
  '--index-sha256',$target,
  '--bundle-manifest-sha256','e34c801ac91036e20a48557edfafecddc6e8e381c285e042ba76075cafe3ee87'
)
$delta = @(
  '-B','scripts/check_m20_headland_update.py','--kit',$kit,
  '--before','.runtime/m20/seawall/packages','--after','.runtime/m20/headland/packages',
  '--after-sha256',$target
)
$win = '.runtime/m20/tuf-venv/Scripts/python.exe'
$linux = (wsl.exe --exec printenv HOME).Trim() + '/.cache/b3d/updater-beacon/bin/python'
& $win @full --report "$dir/update-save-windows.json"
wsl.exe --exec $linux @full --report "$dir/update-save-linux.json"
& $win @delta --report "$dir/delta-windows.json" --export "$dir/car-windows.json"
wsl.exe --exec $linux @delta --report "$dir/delta-linux.json" --export "$dir/car-linux.json"
```
