# Causeway 雙目錄重建與反例

[M20-A05](M20.md) 核對同一台 Windows 主機和 Ubuntu WSL 在兩份隔離建置目錄的結果。重建以 [Causeway 的來源鎖](M20_CAUSEWAY_SOURCE.json) 和 [Headland 前版輸入](M20_CAUSEWAY_BUILD.md)為準。沒有獨立實體機器或對外發行的結論。

## 比對結果

首輪 `b9b07bbf` 和副本 `c8a4c605` 的 2,327 個產品檔逐位元一致。兩邊消除工作空間和建置位置差異後，輸入鎖均為 `731585adfbb98fa41bfc69262c762e75def92b8b8112e1e8c44dbeb0e43b29c3`。詳見[逐檔與原生建置報告](M20_CAUSEWAY_REBUILD.json)。

| 產品 | Windows 相同檔數 / 總數 | Linux 相同檔數 / 總數 |
|---|---:|---:|
| 編輯器 | 2,128 / 2,128 | 145 / 145 |
| 玩家 | 12 / 12 | 10 / 10 |
| SDK | 12 / 12 | 12 / 12 |
| 專服 | 4 / 4 | 4 / 4 |

兩份計畫有不同的工作區、起始版本、建置目錄與快取摘要。八份原始壓縮檔的 SHA-256 皆不同，差異限於 `manifest.json`、`notices/provenance.json` 和 `notices/spdx.json` 中的計畫及衍生識別資料。套用首輪計畫後，副本重新封裝的八包均與首輪逐位元一致。固定計畫與起始版本後，索引也重現首輪摘要。

| 索引 | SHA-256 |
|---|---|
| 首輪 | `551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727` |
| 副本原始輸出 | `d77b849b2755e30a38fc26ac76ec3647212ab79fd8e806a5b21006721e834b6b` |

比對記錄列出的 13 個原生執行檔均重現。兩輪共 16 份編輯器宿主、玩家、專服及客戶端映像各自含有內建地圖的 115 個片段及內容摘要。兩個額外世界的 glTF、場景、世界版本及內容摘要均一致。

## 重建範圍

- 第一份快照對應 `cce8f66b5028e447e97b3dc8408c348263bcb58b`。第二份只複製 524 份輸入，以快照內的地圖編譯器重建第 525 份 `game/play/island_cooked.hpp`。全部檔案都必須符合首份快照，兩個來源目錄的檔案不能共用實體檔。
- 兩輪分開配置 Windows 與 Linux 的編輯器、專服、安裝器、SDK。首輪用 4 個並行編譯工作。副本 Windows 每組和 Linux 編輯器各用 2 個，Linux 專服、安裝器與 SDK 各用 1 個。副本為 Windows 編譯指定獨立的 `TEMP` 與 `TMP`，Linux 編譯指定獨立的 `TMPDIR`。比較時檢查 CMake 快取和 Ninja 記錄、工具鏈、物件檔清單及兩組網路建置識別。
- [三個世界](M20_CAUSEWAY_WORLDS.md)包含內建的 `coast` 和經 M8 重新產生的 `gate`、`lamp`。兩輪各自從凍結的配方建置，使用相同的 Windows 預設暫存路徑，依序建立與釋放空白工作空間。M8 版本包含來源絕對路徑，這項測試只涵蓋同一個暫存位置。切勿並行執行兩個封裝或比對工作。
- 比對工具重新讀取兩邊各自的 M8 工作空間重建應有的產品檔，逐包檢查與封裝內容是否相符。控制實驗在暫存目錄重新封裝副本，僅代換首輪計畫識別碼，另在記憶體內用首輪起始版本重算索引。原包與索引均保持原狀。

## 重現指令

保留首輪 `.runtime/m20/causeway-build`、`causeway-input`、`causeway` 和前版 Headland 的本機輸入。先完成來源審查，因為 `prepare` 會執行快照中的地圖編譯器。重跑時選擇未使用過的副本名稱和輸出檔名。下列指令使用循序建置，TEMP 在封裝前恢復為預設值。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'causewayreplica'
$tool = 'scripts/m20_foundry_rebuild.py'
$pin = '7aea9dbb596a83e561e31ef4b06d992deb8b970158503e2707c25e1fcf03a66f'
python -B $tool prepare --first causeway --second $name --snapshot-sha256 $pin
if ($LASTEXITCODE) { throw 'prepare' }
$oldTemp, $oldTmp = $env:TEMP, $env:TMP
try {
    $env:TEMP = (New-Item -ItemType Directory -Path ".runtime/m20/$name-build/win-temp").FullName
    $env:TMP = $env:TEMP
    $linuxTmp = wsl -d Ubuntu --exec mktemp -d /tmp/causewayreplica.XXXXXXXXXX
    if ($LASTEXITCODE) { throw 'TMPDIR' }
    foreach ($step in 'editor','server','network','support') {
        python -B scripts/m20_tide.py $step --name $name --jobs 2
        if ($LASTEXITCODE) { throw "Windows $step" }
        $jobs = if ($step -eq 'editor') { 2 } else { 1 }
        wsl -d Ubuntu --exec env "TMPDIR=$linuxTmp" python3 -B scripts/m20_tide.py $step --name $name --jobs $jobs
        if ($LASTEXITCODE) { throw "Linux $step" }
    }
} finally {
    $env:TEMP, $env:TMP = $oldTemp, $oldTmp
}
python -B scripts/m20_tide.py pack --name $name
if ($LASTEXITCODE) { throw 'pack' }
python -B $tool compare --first causeway --second $name --snapshot-sha256 $pin --output .runtime/m20/causeway-rebuild.json
if ($LASTEXITCODE) { throw 'compare' }
```

## 隔離反例

使用[首輪交付報告](M20_CAUSEWAY.json)固定 40 份證據，在暫存工作空間校驗 8 份原包，為 `coast`、`gate`、`lamp` 建立一筆預覽事件。分別注入下表缺陷後，工具檢查舊的通過紀錄是否還能用來切換。每一案結束後，先重新校驗完整資料再做下一案。

| 變更 | 驗證結果 |
|---|---|
| 從 Windows 玩家包移除 `notices/nlohmann/LICENSE.MIT` | Windows 玩家包校驗失敗，還原原包後仍無法沿用舊核可 |
| 更改 Windows 玩家包中 `b3d-player.exe` 的一個位元 | Windows 玩家包校驗失敗，還原原包後仍無法沿用舊核可 |
| 移除 `sdk-linux/report.json` | 八包檔案驗證通過。Linux SDK 顯示 `missing`，其餘七格為 `local` |

[三項原始結果](M20_CAUSEWAY_CHANNEL_FAULTS.json)的通道歷史摘要均維持初始值。預覽切換回傳 `EXECUTION_FAILED`。本機缺正式管理端授權，穩定通道均回傳 `PERMISSION_DENIED`。此實驗只確認缺權限時的拒絕行為。

```powershell
$deliveryPin = '17cacb381b996392c9ad38d893d3f76a64b3ebbd4c0d6255e1c6f08651abe7a3'
python -B scripts/m20_foundry_rebuild.py faults --first causeway --manifest docs/game/M20_CAUSEWAY.json --manifest-sha256 $deliveryPin --output .runtime/m20/causeway-channel-faults.json
```
