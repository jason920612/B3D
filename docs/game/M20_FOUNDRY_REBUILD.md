# Foundry 雙目錄重編與發行反例

[M20-A05](M20.md) 要求同一鎖的兩次建置可比對。這裡分別核對原生編譯、產品檔案、完整封裝及發行索引。兩份建置共用開發機與工具鏈，不能替代獨立乾淨機器驗收。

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

## 反例

第一份候選通過完整交付測試後，使用交付時保存的摘要執行以下指令。報告只在本機副本中核對，不修改原始候選、驗收資料或線上通道。

```powershell
python -B scripts/m20_foundry_rebuild.py faults --manifest docs/game/M20_FOUNDRY.json --manifest-sha256 $deliveryPin --output .runtime/m20/foundry-channel-faults.json
```

測試先要求八格均有本機驗收資料，並在臨時工作空間建立一筆預覽事件。逐次移除 Windows 玩家授權附件、變更玩家執行檔一個位元、移除 Linux SDK 的機器報告，各次檢查驗證失敗、拒絕採用及通道歷史不變。第三例必須只缺一格，其餘七格仍有本機驗收。穩定通道另有授權限制，核對是否採用最新失敗結果時也檢查預覽通道。
