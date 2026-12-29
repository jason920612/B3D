# Seawall 雙目錄重編

依 [M20-A05](M20.md) 從同一份 [499 項來源快照](M20_SEAWALL_SOURCE.json) 重新建置。第二份目錄使用新名稱，保留第一份產物與工作空間。Windows Python 與 Linux 編輯器啟動腳本沿用已核對的 [Harborlight](M20_HARBORLIGHT_REBUILD.md) 產品，其他原生程式從來源編譯。這兩份建置共用 Windows 開發機與 WSL，乾淨機器另需獨立驗收。

## 實測結果

首輪 `489a94d4` 與副本 `4020bf59` 的 2,315 個產品檔、世界版本及重新定位後的輸入鎖都相同。兩輪的輸入鎖摘要為 `fbbd18dcd9821487dab07505143d6af2cf47a4af3044c33f951fffab81c3836a`。在[逐包比對與元件清冊](M20_SEAWALL_REBUILD.json)可查原生檔、建置記錄、附件與控制實驗的 SHA-256。

| 產品 | Windows 相同檔數 / 總數 | Linux 相同檔數 / 總數 |
|---|---:|---:|
| 編輯器 | 2,124 / 2,124 | 141 / 141 |
| 玩家 | 10 / 10 | 8 / 8 |
| SDK | 12 / 12 | 12 / 12 |
| 專服 | 4 / 4 | 4 / 4 |

兩輪 Windows 與 Linux 各有四組原生建置。編輯器與玩家組各有 123 和 102 筆物件紀錄，專服與客戶端組各 91 和 90 筆，兩端安裝器和 SDK 每組兩筆。第一輪兩端的專服組使用三個編譯工作，其餘組別及第二輪全部使用兩個。排程差異未改變原生執行檔摘要。

兩份原始索引及八個原始壓縮檔各自不同。計畫的差異只有工作空間識別、起始版本、輸入位置與快取摘要。每個包的差異限於 `manifest.json`、`notices/provenance.json` 和 `notices/spdx.json`。用副本檔案套用首輪計畫識別碼，八包逐位元重現。再固定起始版本後，重算索引也與首輪的 `d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923` 相符。

## 操作

先保留第一份 `.runtime/m20/seawall-build`、`seawall-input`、`seawall` 和前版 Harborlight 的整合紀錄及輸入。執行 `prepare` 只複製來源、快照和設定。既有目錄會被拒絕，請指定新名稱。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$first = 'seawall'
$second = 'seawallreplica'
$pin = 'ffc1dac9297de1d700707f819e9549012261b255b2958b52eaea4a02a40ba498'
$tool = 'scripts/m20_foundry_rebuild.py'
python -B $tool prepare --first $first --second $second --snapshot-sha256 $pin
if ($LASTEXITCODE) { throw 'prepare' }
foreach ($step in 'editor','server','network','support') {
    python -B scripts/m20_tide.py $step --name $second --jobs 2
    if ($LASTEXITCODE) { throw "Windows $step" }
    wsl -d Ubuntu --exec python3 -B scripts/m20_tide.py $step --name $second --jobs 2
    if ($LASTEXITCODE) { throw "Linux $step" }
}
python -B scripts/m20_tide.py pack --name $second
if ($LASTEXITCODE) { throw 'pack' }
python -B $tool compare --first $first --second $second --snapshot-sha256 $pin --output .runtime/m20/seawall-rebuild.json
if ($LASTEXITCODE) { throw 'compare' }
```

## 輸入鎖與比較條件

- 保留兩份 `plan_id` 及所有變動欄位。新增的 `relocated_input_lock_sha256` 另外核對建置位置改變後兩次是否仍使用相同輸入。先確認每一格的 `@CMakeCache.txt` 與該平台實際提供的快取逐位元一致，再用只替換建置目錄名的快取摘要比對。兩次計畫的工作空間 ID、起始 revision 和輸入目錄絕對路徑獨立列出。世界、封裝程式、相依項、檔案清單與所有產品檔摘要仍須一致。
- 另核對各組的原生輸出、編譯器版本、CMake 設定、實際建置參數及 Ninja 的物件與連結紀錄。`scheduling_differences` 列出排程差異。兩次使用不同工作數時，只把 `--parallel` 的數字從編譯設定比對中抽離。
- `same_payload` 比對產品檔，`same_archives` 和 `same_index` 比對兩份實際壓縮檔和索引。再用第二份產品重封，只代換第一份計畫識別碼以檢查是否能重現每一包。最後用第一份起始版本重算第二份索引。控制實驗不寫入任何發行通道。

## 隔離故障驗證

先用[本機交付報告](M20_SEAWALL.json)核對八格本機證據，於臨時工作空間建立一次預覽事件。每次驗證失敗後，使用原先已通過的候選嘗試切換，確認沒有沿用舊資格。最後恢復全部輸入並重新驗證。

```powershell
$deliveryPin = '81592be0e646a88ec3e1963ac6c67ff9cbfc9fa12f13b76259c32cbaad2c90ed'
python -B scripts/m20_foundry_rebuild.py faults --first seawall --manifest docs/game/M20_SEAWALL.json --manifest-sha256 $deliveryPin --output .runtime/m20/seawall-channel-faults.json
```

[三次反例](M20_SEAWALL_CHANNEL_FAULTS.json)都阻止了預覽切換，均回 `EXECUTION_FAILED`。穩定通道另受授權限制，均回 `PERMISSION_DENIED`。事件歷史摘要三次都與初始值相同。

| 反例 | 驗證結果 |
|---|---|
| 從 Windows 玩家包刪除 nlohmann 授權 | 壓縮檔摘要與發行索引不符 |
| 變更 Windows 玩家執行檔一個位元 | 壓縮檔摘要與發行索引不符 |
| 只移除 Linux SDK 驗收報告 | 八份包的檔案檢查均通過，僅該格標為 `missing`，其餘七格維持 `local` |

另以交付報告鎖定的 `archive-check/archive-report.json` 核對內層檢查。八包各自重封兩次都與原包相同。刪授權或改檔後重新計算外層摘要，內層仍逐包回 `Missing notices` 或 `Member mismatch`。
