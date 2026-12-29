# Foundry 雙目錄重編與發行反例

[M20-A05](M20.md) 要求同一鎖的兩次建置可比對。這裡分別核對原生編譯、產品檔案、完整封裝及發行索引。兩份建置共用開發機與工具鏈，不能替代獨立乾淨機器驗收。

## Foundry 結果

第一份 `72725643` 與第二份 `712d5360` 從同一份 494 檔快照重新編譯。兩輪各八組原生建置都保有獨立 CMake 快取與 Ninja 紀錄。兩次編譯器版本、重新定位後的參數和快取、物件名稱均相同。兩輪各 2,315 個產品檔有 10 個位置不同，均在 Windows。八個原始壓縮檔的 SHA-256 都不同，`compare` 傳回 1。見[兩輪完整逐檔差異、元件清冊和發行識別資料](M20_FOUNDRY_REBUILD.json)。

| 產品 | Linux 相同檔數 / 總數 | Windows 相同檔數 / 總數 | Windows 有差異的檔案 |
|---|---:|---:|---|
| 編輯器 | 141 / 141 | 2,120 / 2,124 | `b3d-editor.exe`、`b3d-install.exe`、內附的 `b3d-game.exe` 和 `b3d-island.exe` |
| 玩家 | 8 / 8 | 7 / 10 | `b3d-player.exe`、`b3d-client.exe`、`b3d-install.exe` |
| SDK | 12 / 12 | 11 / 12 | `b3d-install.exe` |
| 專服 | 4 / 4 | 2 / 4 | `b3d-install.exe`、`b3d-server.exe` |

Linux 以 Clang 21.1.8 編譯，編輯器與玩家、專服與客戶端、安裝器、SDK 各有 97、90、2、2 份物件紀錄。Linux 的 165 個產品檔雖然相同，但內建 `coast` 世界的版本摘要取自兩平台的玩家和專服檔案鎖。Windows 的差異使其從 `f9a2fd63` 變為 `dcefa613`，連帶改變 Linux 包的清單和附件。只對齊 `plan_id` 仍有差異。針對產品檔完全一致的 Linux 四包，再把世界版本固定為第一份的紀錄，四包都逐位元重現，見 `same_with_first_plan_and_worlds`。沒有將控制實驗產物放回任一候選。

## 重現方法

先按[首份建置](M20_FOUNDRY_BUILD.md)完成來源快照。第二份只複製 `source/`、`snapshot.json` 與 `profile.json`，驗明快照、前版索引及逐檔摘要。兩份來源不可共用同一實體檔。先保留原始工作樹直到兩份封裝完成，以供建置工具檢查快照漂移。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$pin = '28fc64e27e219515f650576d23ee32f4e17dc16fdac8fbd572b66c03f4aa6c7b'
$second = 'foundryreplica'
$tool = 'scripts/m20_foundry_rebuild.py'
python -B $tool prepare --second $second --snapshot-sha256 $pin
if ($LASTEXITCODE) { throw 'prepare' }
foreach ($step in 'editor','server','network','support') {
    python -B scripts/m20_tide.py $step --name $second --jobs 2
    if ($LASTEXITCODE) { throw "Windows $step" }
    wsl -d Ubuntu --exec python3 -B scripts/m20_tide.py $step --name $second --jobs 2
    if ($LASTEXITCODE) { throw "Linux $step" }
}
python -B scripts/m20_tide.py pack --name $second
if ($LASTEXITCODE) { throw 'pack' }
python -B $tool compare --second $second --snapshot-sha256 $pin --output .runtime/m20/foundry-rebuild.json
if ($LASTEXITCODE) { throw 'compare' }
```

候選和報告名稱需為新名稱。兩個平台各有原生編輯器與玩家、專服與客戶端、安裝器、SDK 四組建置。每組只接受一次成功設定與一次建置，核對 CMake 參數與目錄、編譯器版本、Ninja 物件和連結紀錄、最終檔案與包內內容。Windows 編輯器的 Python 執行環境與 Linux 編輯器啟動腳本取自已鎖定的 Breakwater。系統庫、編譯器和外部開發套件沿用本機環境。

## 讀取差異

- `native` 保留各自的建置快取、Ninja 記錄與原生程式摘要。`native_differences` 比較編譯器版本、建置參數、物件名稱及 CMake 設定，只在比對文字時以共同名稱代替兩個建置目錄名稱。
- `plan_differences` 列出計畫有差異的 JSON 欄位。工作空間、起始版本、輸入路徑與 CMake 快取屬於發行計畫，各自產生新的 `plan_id`。原始索引與包的摘要仍逐一列出。
- `packages` 按檔名列出產品內容、附件、清單欄位及索引列的變化。控制實驗以第二份自己的檔案、指南與封裝設定，僅將計畫識別碼換成第一份，重新推導 `build_id`、產生附件並壓縮。臨時包不進入發行目錄。若 `same_with_first_plan` 成立，表示在同一計畫識別碼下可重現第一份包的全部位元組。原始包是否逐位元相同另見 `same_archives`。
- `compare` 在驗證兩組建置及產物後才寫出報告。若兩份的建置條件有差異、任一產品內容不同，或替換計畫識別碼後仍無法重現，保留差異報告並傳回非零狀態。單純的發行識別資料差異另記在報告中。

### Windows 原生檔實測

兩次皆由 MSVC 19.44.35228.0 產生。四組依序有 122、91、2、2 份物件記錄，兩次的名稱一致。SDK 程式與 SDK 原生安裝目錄逐位元一致。另六個執行檔的 SHA-256 不同。安裝器會進入四種產品，所以 SDK 原生檔一致也不能推得整個 SDK 包一致。

`windows_deltas` 只讀取編譯輸出。為了找出差異來源，先在記憶體副本遮去 PE 的 COFF 與偵錯目錄時間欄、重現記錄，再遮去 MSVC 匿名命名空間 `?A0x` 後的八個十六進位數字。沒有更動候選或用這些副本驗證發行。

| 檔案 | 比較結果 |
|---|---|
| `b3d-game.exe`、`b3d-island.exe`、`b3d-client.exe`、`b3d-server.exe`、`b3d-install.exe` | 原始 `.text` 相同，區段差異位於 `.data` 和 `.rdata`。只遮 PE 欄位仍不同，再遮匿名識別字後，整檔其餘位元組一致。 |
| `b3d-editor.exe` | 兩份均含各自建置目錄的 UTF-16 字串，對應開發環境找不到可攜啟動腳本時使用的 `B3D_EDITOR_ROOT` 後備路徑。`.text`、`.rdata`、`.data` 與 `.reloc` 都有變動，無法只靠上述欄位解釋。 |

## 反例

第一份候選通過完整交付測試後，使用交付時保存的摘要執行以下指令。報告只在本機副本中核對，不修改原始候選、驗收資料或線上通道。

```powershell
$deliveryPin = '580a811be46112e1e2f9d976a82a820496038710fe2910d228439f7ec9f7b99c'
python -B scripts/m20_foundry_rebuild.py faults --manifest docs/game/M20_FOUNDRY.json --manifest-sha256 $deliveryPin --output .runtime/m20/foundry-channel-faults.json
```

測試先要求八格均有本機驗收資料，並在臨時工作空間建立一筆預覽事件。逐次移除 Windows 玩家授權附件、變更玩家執行檔一個位元、移除 Linux SDK 的機器報告，各次檢查驗證失敗、拒絕採用及通道歷史不變。第三例必須只缺一格，其餘七格仍有本機驗收。穩定通道另有授權限制，核對是否採用最新失敗結果時也檢查預覽通道。

Foundry 首份候選已跑完三項[隔離反例](M20_FOUNDRY_CHANNEL_FAULTS.json)。前兩次由外層 `artifact_id` 檢查擋下，第三次八份壓縮包全數通過，只有 Linux SDK 標成 `missing`，其餘七格保持 `local`。三次的預覽切換都回 `EXECUTION_FAILED`，穩定通道都回 `PERMISSION_DENIED`，事件歷史摘要都與初始值一致。每次恢復完整輸入後重新驗證均可通過本機預覽。

另以[交付報告](M20_FOUNDRY.json)鎖定的 `archive-check/archive-report.json` 核對封裝層。八包各以既有產品檔重新壓縮兩次，與各自原包完全相同。逐包刪授權、改檔後即使重新計算外層摘要，內層仍分別回 `Missing notices` 與 `Member mismatch`。這項重封結果只涵蓋固定的現有產品檔案，跨目錄重編仍有上列 Windows 差異。
