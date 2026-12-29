# 差分更新器可攜版驗收

從 [M20 差分原型](M20_DELTA.md)的獨立副本建置兩份新的可攜工具，使用原有 PyInstaller 鎖定環境及差分模組。成品在工作樹的 `.runtime/m20/delta-portable-5190ee4c/archives`。未覆蓋先前交付檔。每個平台從最終壓縮檔解開至獨立暫存目錄，逐檔核對建置摘要後，執行其中的更新器。工具未載入工作樹的 Python 更新程式。測試倉及驗收驅動仍由 Python 提供。

| 平台 | 成品 | 包內檔數 | 壓縮檔大小 | 由 Harborlight 更新至 Seawall 的玩家差分 | 玩家完整包 |
|---|---|---:|---:|---:|---:|
| Windows x64 | `b3d-update-windows-x64.zip` | 129 | 13,264,247 | 3,115,397 | 3,709,074 |
| WSL2 Ubuntu x64 | `b3d-update-linux-x64.tar.gz` | 108 | 15,306,294 | 4,383,556 | 4,835,361 |

單位為位元組。兩端各執行 12 筆命令，均先安裝起始版，再由原包玩家存下第 300 步。主簽章不合格時未索取任何目標，安裝指標和原始存檔不變。取得合格的索引後，各以一筆差分請求、零筆新整包請求完成更新。關閉倉庫後以新版玩家接續進度並另存，再由原生安裝器回退及重開原存檔。四次均在第 5,207 步返港，終態摘要一致。新舊存檔皆保留，摘要未變。

詳見[獨立版報告](M20_DELTA_PORTABLE.json)。這是同一台開發機的回送 HTTP 驗收，使用短期 TUF 金鑰。未重驗外部服務、乾淨主機或正式簽署。獨立版只測試上述玩家路線，其他產品與授權回退見[來源版實驗](M20_DELTA_INSTALL.md)。

## 重現

在副本根目錄執行，將 `$base` 指向已完成本機驗收的 M20 工作區，輸出和報告各自使用新位置。依賴與工具鏈見[建置文件](M20_UPDATER_BUILD.md)。

```powershell
$base = '..'
$out = "$base/delta-portable-5190ee4c"
python -I -B scripts/build_m20_updater.py --output "$out/windows"
wsl -d Ubuntu --exec python3 -I -B scripts/build_m20_updater.py --output "$out/linux"
python -B scripts/package_m20_updater.py $out "$out/archives"
$params = @('-B', 'scripts/check_m20_delta_portable.py',
  '--before', "$base/harborlight/packages", '--after', "$base/seawall/packages",
  '--before-pin', '36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d',
  '--after-pin', 'd702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923',
  '--kit', "$out/archives")
& "$base/tuf-venv/Scripts/python.exe" @params --report "$out/portable-win-1.json"
$linuxHome = (wsl -d Ubuntu --exec printenv HOME).Trim()
wsl -d Ubuntu --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" @params --report "$out/portable-linux-1.json"
```

測試會讀取已知來源的 Harborlight 原生安裝器。各平台需保留 `harborlight/離線 測試/<平台>/player` 下的原封解壓資料。原始回報與兩份建置清單的 SHA-256 均記錄於[獨立版報告](M20_DELTA_PORTABLE.json)。
