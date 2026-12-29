# Headland 雙目錄重編

[M20-A05](M20.md) 從[同一份來源清單](M20_HEADLAND_SOURCE.json)重建兩套 Windows、Linux 玩家、編輯器、專服和 SDK。兩份建置使用獨立目錄、CMake 快取、Ninja 記錄和發行工作空間。本次共用 Windows 開發機及 WSL，兩份 Windows Python 與 Linux 編輯器啟動腳本沿用已核對的 Seawall 檔案。

## 結果

首輪 `9a535727` 和副本 `480e5732` 的 2,317 個產品檔逐位元相同，重新定位後的輸入鎖均為 `e5563d221384651923526749c31d4d828bde5ed10424f3666da2bbd10bc55c9d`。兩平台編輯器和專服在兩次重編的八個網路建置識別碼也都相同。詳見[逐檔差異、元件清冊與原生建置紀錄](M20_HEADLAND_REBUILD.json)。

| 產品 | Windows 相同檔數 / 總數 | Linux 相同檔數 / 總數 |
|---|---:|---:|
| 編輯器 | 2,125 / 2,125 | 142 / 142 |
| 玩家 | 10 / 10 | 8 / 8 |
| SDK | 12 / 12 | 12 / 12 |
| 專服 | 4 / 4 | 4 / 4 |

兩次原始壓縮檔與發行索引的 SHA-256 各自不同。發行計畫的變動只有工作空間識別、起始版本、建置目錄及快取摘要。每包只有 `manifest.json`、`notices/provenance.json` 和 `notices/spdx.json` 受識別資料影響。以副本的內容重封，只代換首輪計畫識別碼，八包逐位元重現。再固定首輪起始版本，重算索引也符合首輪的 `8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975`。這些控制實驗沒有替換磁碟上的發行包或切換通道。

Windows、Linux 的編輯器與玩家建置分別產生 125、115 筆物件紀錄，專服與客戶端分別有 93、92 筆，兩端 SDK 和安裝器每組兩筆。第二次 Linux 的 SDK 及安裝器各用一個編譯工作，其他各組均用兩個。兩輪的 13 個原生執行檔及 SDK 安裝目錄內容一致。

## 從 M5 來源重新產生地圖

第二份只複製 510 個檔案。工具先核對這些輸入，再從副本執行 `scripts/build_m10_island.py`，產生 `map.json` 和第 511 個檔案 `game/play/island_cooked.hpp`。後者必須逐位元符合首份來源鎖，才能進入原生建置。第一份的標頭未複製到第二份目錄。

本次從燈塔、道路工具及城市來源產生 77 個節點與 600 公尺道路。程式分開記錄六個來源 JSON 的原始 SHA-256 及地圖編譯器把 CRLF 轉成 LF 後使用的內容摘要。兩份 C++ 標頭內的字串分段逐一接回，均與副本的地圖 JSON 位元組一致。地圖內容摘要為 `e3f438c2f8c1de12fa8ad3a17ddcb5402128d4ca113cbf39b5d3e899cbadf261`，兩份標頭摘要為 `7353082aad28b8e6fd6c4f3d0d68408b3b3885538b6d62025e648c20896a8980`。

在首輪與副本的 Windows、Linux 原生宿主、玩家、專服與客戶端中，共檢查 16 份二進位檔。每份都找到全部 115 個內容片段和相同的地圖摘要。此檢查確認資料內嵌，遊戲時的實際行為另由交付測試核對。

## 重現

保留 Headland 第一份建置的 `.runtime/m20/headland-build/`、`headland-input/`、`headland/`、Seawall 的索引與執行環境。每次為副本和報告選擇新名稱。請先核對來源清單，僅對可信任的快照執行 `prepare`，此操作會執行快照中的地圖編譯器。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$first = 'headland'
$second = 'headlandreplica'
$pin = '3bab511ace476ac98a6e0c895c525f5bfec33696bfdf9219eeb42da0061ca02d'
$tool = 'scripts/m20_foundry_rebuild.py'
python -B $tool prepare --first $first --second $second --snapshot-sha256 $pin
if ($LASTEXITCODE) { throw 'prepare' }
foreach ($step in 'editor','server','network','support') {
    python -B scripts/m20_tide.py $step --name $second --jobs 2
    if ($LASTEXITCODE) { throw "Windows $step" }
    $linuxJobs = if ($step -eq 'support') { 1 } else { 2 }
    wsl -d Ubuntu --exec python3 -B scripts/m20_tide.py $step --name $second --jobs $linuxJobs
    if ($LASTEXITCODE) { throw "Linux $step" }
}
python -B scripts/m20_tide.py pack --name $second
if ($LASTEXITCODE) { throw 'pack' }
python -B $tool compare --first $first --second $second --snapshot-sha256 $pin --output .runtime/m20/headland-rebuild.json
if ($LASTEXITCODE) { throw 'compare' }
```

## 如何比對

依 [Seawall 的輸入鎖檢查](M20_SEAWALL_REBUILD.md#輸入鎖與比較條件)核對八組原生建置、逐包內容、原始索引與控制重封。另比對兩平台編輯器和專服的網路建置識別碼，確認編輯器內嵌的專服與該平台專服包使用的程式相同，連線客戶端只出現在玩家包。副本用於目錄變動和重編檢查，首輪的圖形、連線及交付實測另行記錄。

## 隔離反例

以[首輪交付摘要](M20_HEADLAND.json)固定 40 份證據，包含兩端編輯器串流報告。先在隔離工作空間確認八格本機證據齊全，建立預覽事件，再依次注入三項缺陷。每次都驗證舊的核可結果不能繼續使用，恢復完整檔案後重新驗證。

```powershell
$deliveryPin = '870ed54fff31b757278d792ed52e11ee74002c94a1f662c24cae5b5806c35977'
python -B scripts/m20_foundry_rebuild.py faults --first headland --manifest docs/game/M20_HEADLAND.json --manifest-sha256 $deliveryPin --output .runtime/m20/headland-channel-faults.json
```

[三次結果](M20_HEADLAND_CHANNEL_FAULTS.json)皆拒絕預覽切換，回 `EXECUTION_FAILED`，歷史摘要均與初始值相同。另受授權限制的穩定通道均回 `PERMISSION_DENIED`。

| 反例 | 驗證結果 |
|---|---|
| 從 Windows 玩家包刪除 nlohmann 授權附件 | 壓縮檔摘要與發行索引不符 |
| 只改 Windows 玩家執行檔一個位元 | 壓縮檔摘要與發行索引不符 |
| 只移除 Linux SDK 機器報告 | 八包檔案驗證都通過，僅該格為 `missing`，其餘七格為 `local`，兩端編輯器串流證據仍有效 |

另核對交付摘要中的 `archive-check/archive-report.json`，八包各重封兩次都與原包相同。刪授權或改檔後即使重算壓縮檔摘要，內層仍逐包回 `Missing notices` 或 `Member mismatch`。
