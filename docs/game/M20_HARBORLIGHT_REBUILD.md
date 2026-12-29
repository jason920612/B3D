# Harborlight 雙目錄重編

[M20-A05](M20.md) 追蹤 [Foundry 實驗](M20_FOUNDRY_REBUILD.md)找到的六個 Windows 原生檔差異。這次另取 494 檔快照，將原始碼複製到長度不同的目錄，分開設定 CMake、編譯、連結及封裝。兩次建置的排程上限不同，仍使用相同的原始碼、平台工具鏈、功能設定及前版依賴。

## 結果

首輪 `6206af89` 與第二輪 `a5756b68` 的 2,315 個產品檔逐位元一致，世界版本也相同。兩個平台共八組原生建置的編譯設定一致。見[逐包差異、元件清冊與重封摘要](M20_HARBORLIGHT_REBUILD.json)。

| 產品 | Windows 相同檔數 / 總數 | Linux 相同檔數 / 總數 |
|---|---:|---:|
| 編輯器 | 2,124 / 2,124 | 141 / 141 |
| 玩家 | 10 / 10 | 8 / 8 |
| SDK | 12 / 12 | 12 / 12 |
| 專服 | 4 / 4 | 4 / 4 |

原始八包與發行索引的 SHA-256 各自不同。發行計畫的差異只有工作空間、起始版本、兩個輸入目錄和各產品的建置快取摘要。每包均只有 `manifest.json`、`notices/provenance.json` 和 `notices/spdx.json` 受識別資料影響。用第二份產品檔套用第一份的計畫識別碼重封，八包完全重現。再固定起始版本後，重新計算的索引摘要也精確符合首輪的 `36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d`。此結果限本機 Windows 與 WSL 環境。

## Windows 原生比對

首輪採每組三個編譯工作，第二輪採兩個。兩份 Windows 編輯器與玩家各有 122 筆物件紀錄，專服與客戶端各 91 筆，SDK 和安裝器各兩筆。七個原生執行檔的 SHA-256 全數一致，沒有套用任何欄位遮罩，SDK 安裝目錄的檔案摘要也一致。Foundry 的六個原生檔差異在這兩輪均未出現。

兩份編輯器啟動器均不含各自的建置目錄名稱。發行組開啟 `B3D_PORTABLE_RELEASE` 後，編譯器收到來源及建置目錄映射，啟動器也不再依賴開發機路徑。對兩份實際產品的判定仍以輸出內容為準。

## Linux 原生比對

兩輪使用 Clang 21.1.8。含 `advanced` 的編輯器與玩家各有 102 筆物件紀錄，專服與客戶端各 90 筆，安裝器和 SDK 各兩筆。四組共六個原生執行檔摘要一致，SDK 安裝目錄逐檔相同。八組建置的編譯工作上限都從三降為二，這是本輪唯一的排程參數差異。

## 重現步驟

先依照[第一份建置](M20_HARBORLIGHT_BUILD.md)保留完整的來源快照、鎖、原生輸出、驗收紀錄和八個產品包。若更換候選名稱，請同步更換以下變數。每次為副本和報告選擇全新名稱。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$first = 'harborlight'
$second = 'harborlightreplica'
$pin = '614295af91e9b29fb028d142e9d9332014625133ccabe1452526c31cb31a54a6'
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
python -B $tool compare --first $first --second $second --snapshot-sha256 $pin --output .runtime/m20/harborlight-rebuild.json
if ($LASTEXITCODE) { throw 'compare' }
```

## 如何判讀

- 先檢查原始碼、來源鎖與前版索引，再核對每一組編譯及連結實際產出的檔案。兩組使用的 Windows Python 與 Linux 啟動器沿用 Foundry 已驗證的檔案。這些相依項沒有從頭編譯。
- `native` 中的 `cmake_arguments_sha256` 保留並行度，僅代換目錄名。`cmake_settings_sha256` 額外代換 `--parallel` 數字，將排程差異另外列在 `scheduling_differences`。每組仍核對命令目標、編譯器版本、重新定位後的快取與物件名稱，任何其他建置條件不同都會回報。
- 原始產品檔及壓縮檔分開比對。工作區建立時各自產生識別與起始版本，原生快取也記錄絕對路徑，故兩份同源建置會產生不同發行計畫。控制實驗以第二份的原始檔案及中繼資料重封，只代換第一份的計畫識別碼，重新計算 `build_id`、所有附件和壓縮內容。再以同一計畫識別碼和起始版本計算整份索引，保留第二份的產品順序及所有其他參數。控制索引只在記憶體比較，沒有寫回任何發行通道。
- `same_archives` 和 `same_index` 描述原始兩版。`same_with_first_plan` 和 `same_index_with_first_plan_and_revision` 描述上述控制實驗。若世界鎖、任何產品檔或清單內容仍有差異，控制實驗無法通過。

## 三種反例

使用[本機交付摘要](M20_HARBORLIGHT.json)和同一套[隔離反例工具](M20_FOUNDRY_REBUILD.md#反例)在臨時工作空間重驗。首輪八格均有本機證據，先建立一筆預覽事件，然後逐一注入三種缺陷。每輪都檢查通道歷史並恢復原始輸入，沒有更改發行候選。

```powershell
$deliveryPin = 'e7f6848e8286a0a2548730e91dbe005a39bdb0e25089251f1b95720963c476a0'
python -B scripts/m20_foundry_rebuild.py faults --first harborlight --manifest docs/game/M20_HARBORLIGHT.json --manifest-sha256 $deliveryPin --output .runtime/m20/harborlight-channel-faults.json
```

| 缺陷 | 觀察結果 |
|---|---|
| Windows 玩家缺少 nlohmann 授權附件 | 壓縮檔摘要不同，該格驗證失敗。 |
| Windows 玩家執行檔只改一個位元 | 壓縮檔摘要不同，該格驗證失敗。 |
| 只移除 Linux SDK 機器報告 | 八包檔案驗證全過，僅 Linux SDK 為 `missing`，其餘七格均為 `local`。 |

[三次失敗報告](M20_HARBORLIGHT_CHANNEL_FAULTS.json)的預覽切換均回 `EXECUTION_FAILED`，穩定通道均回 `PERMISSION_DENIED`，歷史摘要保持相同。恢復完整輸入後，本機預覽驗證均可重新通過。另依交付摘要核對 `archive-check/archive-report.json`，八包各以既有輸入重封兩次皆與原檔相符，刻意移除授權或更改內部檔案後，即使重算外層摘要，內層仍逐包拒絕。穩定通道另有簽署、實機及散布授權限制。
