# Inlet 雙目錄重建與通道驗收

## 結果

依 [M20-A05](M20.md) 比對首輪和副本的八包，**2,327 份產品檔全部逐位元相同**，包含 13 個原生執行檔。[逐檔紀錄](M20_INLET_REBUILD.json)另列 CMake 設定、物件清單、內嵌海島、兩個可攜場景及各輪的預覽事件摘要。這次在同一台 Windows 主機及其 Ubuntu WSL2 內使用兩份獨立目錄，未測不同實體主機。

| 產品 | Windows 相同檔數 / 總數 | Linux 相同檔數 / 總數 |
|---|---:|---:|
| 編輯器 | 2,128 / 2,128 | 145 / 145 |
| 玩家 | 12 / 12 | 10 / 10 |
| SDK | 12 / 12 | 12 / 12 |
| 專服 | 4 / 4 | 4 / 4 |

| 輪次 | 發行 ID 前八碼 | 原始索引 SHA-256 |
|---|---|---|
| 首輪 | `c2404663` | `4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60` |
| 副本 | `ec89359e` | `15d90ab8e2c550267109762e2bc5a7681260992f6bc1eff868c88effe43b3dac` |

兩份計畫的工作區、基礎修訂、建置目錄與快取摘要不同。逐項核對原始快取後消除目錄差異，兩邊輸入鎖同為 `d946857681c43e74ee853c99725af9fa2b2a98ca8520c04516313d716edd32bb`。八個原始壓縮檔的摘要各自不同，差異限於 `manifest.json`、`notices/provenance.json` 和 `notices/spdx.json`。在暫存目錄以副本資料及首輪計畫識別碼重新封裝後，八包皆重現首輪位元組。另在記憶體中以首輪基礎修訂重算發行索引，摘要也重現首輪結果。兩份正式索引及原包均保留。

## 驗證範圍

- 副本取自 [Inlet 的 525 份輸入](M20_INLET_SOURCE.json)，其中 524 份按原內容複製，另用快照內的地圖編譯器重新生成 `game/play/island_cooked.hpp`。兩邊沒有共用實體來源檔。各輪兩端共八個編輯器宿主、玩家、專服與客戶端映像各自含有 115 段地圖資料和完整內容摘要。
- 首輪 Windows 各四工，Linux 各三工。副本 Windows 各兩工，Linux 編輯器及專服各三工，Linux 安裝器及 SDK 各兩工。各組的工具版本、設定、物件清單與消除建置位置差異後的快取皆相同。副本的物理、光照、座位交接和 5,207 步完整任務均通過。Windows 副本陰影檢查首次通過，首輪曾重試的情況見[首輪建置紀錄](M20_INLET_BUILD.md)。
- 兩輪分開編譯 `gate` 和 `lamp`，再分別使用新暫存工作區重算。原始 glTF、可攜來源、編譯場景、世界修訂和內容摘要均相同。兩輪各自以 [Estuary 前版](M20_ESTUARY_INTEGRATION.json) 執行預覽切換、並行衝突、冪等重送和回滾，事件世代均為 1、2、3。與 Estuary 相比，兩份 M8 內容保持相同，`coast` 的內嵌版本隨玩家變更。

## 重現

保留同版原始碼、已核對的首輪建置目錄、封裝輸入和完整候選，另需 Estuary 索引與前版輸入。先審閱快照內的地圖編譯器。以下指令按序重建，實際驗收時兩平台和兩組原生程式可重疊建置。名稱和報告路徑須未使用過。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$tool = 'scripts/m20_foundry_rebuild.py'
$name = 'inletreplica'
$build = ".runtime/m20/$name-build"
$pin = '02498da7489acbc4f8a6cc08e842e3cb80a542a5b19535c927e083e2d21844b2'
python -B $tool prepare --first inlet --second $name --snapshot-sha256 $pin
if ($LASTEXITCODE) { throw 'prepare' }
$oldTemp, $oldTmp = $env:TEMP, $env:TMP
try {
    $env:TEMP = (New-Item -ItemType Directory -Path "$build/win-temp" -ErrorAction Stop).FullName
    $env:TMP = $env:TEMP
    $linuxTmp = wsl -d Ubuntu --exec mktemp -d /tmp/inletreplica.XXXXXXXXXX
    if ($LASTEXITCODE) { throw 'TMPDIR' }
    foreach ($step in 'editor','server','support','network') {
        python -B scripts/m20_tide.py $step --name $name --jobs 2
        if ($LASTEXITCODE) { throw "Windows $step" }
        $jobs = if ($step -in 'editor','server') { 3 } else { 2 }
        wsl -d Ubuntu --exec env "TMPDIR=$linuxTmp" python3 -B scripts/m20_tide.py $step --name $name --jobs $jobs
        if ($LASTEXITCODE) { throw "Linux $step" }
    }
} finally {
    $env:TEMP, $env:TMP = $oldTemp, $oldTmp
}
python -B scripts/m20_seawall.py $build
if ($LASTEXITCODE) { throw 'Windows preflight' }
wsl -d Ubuntu --exec env "TMPDIR=$linuxTmp" python3 -B scripts/m20_seawall.py $build
if ($LASTEXITCODE) { throw 'Linux preflight' }
python -B scripts/m20_seawall.py $build --verify
if ($LASTEXITCODE) { throw 'compatibility' }
python -B scripts/m20_tide.py pack --name $name
if ($LASTEXITCODE) { throw 'pack' }
python -B $tool compare --first inlet --second $name --snapshot-sha256 $pin --output .runtime/m20/inlet-rebuild.json
if ($LASTEXITCODE) { throw 'compare' }
```

## 預覽通道的三項反例

以[首輪驗收報告](M20_INLET.json)固定 40 份證據。在全新的離線工作區核對八份原包及全部機器紀錄後，先建立一筆預覽切換，再分別加入下列缺陷。每案均使用副本，結束後重新驗證完整資料。測試後另核對首輪索引與八個原始壓縮檔的 SHA-256，均保持不變。

| 隔離副本中的變更 | 觀察結果 |
|---|---|
| 移除 Windows 玩家包的 `notices/nlohmann/LICENSE.MIT` | 只有 Windows 玩家包校驗失敗，還原原包仍不能沿用舊核可 |
| 翻轉 Windows 玩家包中 `b3d-player.exe` 的一個位元 | 只有 Windows 玩家包校驗失敗，還原原包仍不能沿用舊核可 |
| 移除 `sdk-linux/report.json` | 八包檔案校驗皆通過，Linux SDK 的機器證據為 `missing`，其餘七格為 `local` |

[三案紀錄](M20_INLET_CHANNEL_FAULTS.json)均顯示預覽切換回覆 `EXECUTION_FAILED`，通道歷史摘要維持初始值。未提供正式通道管理權限，三次正式切換均回覆 `PERMISSION_DENIED`，只驗證了缺少授權時的拒絕行為。

```powershell
$pin = 'd4092ad1973248cd4e6ed005be9ba59ed36cdfafb6f77be4bc04bfeeb8172df1'
python -B scripts/m20_foundry_rebuild.py faults --first inlet --manifest docs/game/M20_INLET.json --manifest-sha256 $pin --output .runtime/m20/inlet-channel-faults.json
if ($LASTEXITCODE) { throw 'faults' }
```
