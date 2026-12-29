# M20 選配跨版差分

**兩版壓縮檔沒有共用的 4 MiB 塊時，仍可重用未變動的成員。** 原始碼版更新器可明確指定一份舊包摘要，從同一次 TUF 驗證取得新包和較小的差分檔授權。重組的新包與直接下載的包逐位元相同。未要求差分的更新命令沿用原有流程。沒有建立正式倉庫、簽署正式產品、修改通道或重封可攜更新器。

## 實測

下表為 Windows x64 與同機 WSL2 Ubuntu x64 的本機回送 HTTP 實收目標資料，單位為位元組。測試倉使用臨時 TUF 金鑰。每一列都分別驗證原有區塊下載及選配差分，核對 HTTP 狀態、實收長度、整包、分塊與逐檔清單。第一條路線是 Harborlight 至 Seawall，第二條是經新一代中繼資料授權，從 Seawall 切回較早的 Foundry。詳見[比對摘要](M20_DELTA.json)與[安裝及回退實測](M20_DELTA_INSTALL.md)。

| 產品 | Seawall 原包 | Seawall 差分 | Foundry 原包 | Foundry 差分 |
|---|---:|---:|---:|---:|
| Windows 玩家 | 3,709,074 | 3,115,397 | 3,672,742 | 3,331,054 |
| Windows 編輯器 | 20,089,022 | 4,512,779 | 20,029,785 | 4,854,654 |
| Windows 專服 | 1,903,799 | 1,513,845 | 1,889,571 | 1,751,800 |
| Windows SDK | 574,434 | 2,483 | 574,435 | 255,537 |
| Linux 玩家 | 4,835,361 | 4,383,556 | 4,599,231 | 4,148,576 |
| Linux 編輯器 | 5,293,193 | 4,505,736 | 4,856,543 | 4,080,705 |
| Linux 專服 | 2,484,212 | 2,204,511 | 2,465,264 | 2,185,341 |
| Linux SDK | 347,579 | 2,487 | 347,575 | 2,485 |
| 合計 | 39,236,674 | 20,240,794 | 38,435,146 | 20,610,152 |

兩組節省 48.41% 與 46.38%。只計封裝或差分回應內容，不含 HTTP 標頭、索引與中繼資料。核驗未測量外網、端到端效能或安裝尖峰。兩平台的 SDK 另驗無差分、已簽但無效的重組資料、傳輸中差分損壞和兩條路徑均損壞。後者回報完整性錯誤，沒有發布新包。兩端玩家各在兩條路線測試正常、舊包缺失及損壞，12 個安裝根共執行 144 筆命令。主簽章失敗時沒有請求任何目標檔。

## 呼叫方式

執行 `python -B -m b3d.m20_update capabilities` 查看選配旗標。依照[更新器操作指南](M20_UPDATE.md)設定原有全部參數，將命令入口換成 `python -B -m b3d.m20_update update`，另加 `--delta-base-sha256 <舊包 artifact_id>`。這個雜湊屬於起始平台、產品的壓縮檔，與發行 ID、索引摘要及安裝器摘要各自獨立。來源必須存在於同一專用快取的 `archives/<舊包 artifact_id>`。切換仍以 `--expected-release-id` 核對每個安裝根。

* 同一次 TUF 更新先核對主角色、時效、索引及新包授權。任何主流程失敗均直接停止。只有通過後才查同一代頂層 targets 中的選配目標。檔名為 `b3d-delta-<pair>.v1`，其中 `pair` 是前後兩包小寫十六進位摘要依序串接成 ASCII 再取 SHA-256。
* 差分為 zlib 壓縮的版本標頭、目標原始清單與改變成員的內容。未改變成員從重新驗證過的舊包取得。執行端核對來源及目標長度與摘要、平台、產品、清單及每個成員，再使用現有封裝器在獨立暫存位置重組。不執行差分提供的程式，不依照差分路徑解壓。只有整包長度、摘要和封裝驗證通過才會原子發布到快取，後續仍使用原有展開及安裝流程。
* 成功時 `result.transfer.mode` 為 `delta`。缺舊包、摘要不符、未提供較小且有效的簽署目標、容量不合或重組不符時，改走原有已授權的完整包傳輸。該流程可沿用已驗證的塊。原因見 `result.transfer.delta.details`，總接收量及請求紀錄包含失敗的差分嘗試。損壞重試可能比直接下載整包多用流量。
* 此原型只嘗試不超過 64 MiB 的壓縮包，展開成員合計與解碼後的差分各限 96 MiB，檔案數上限 8,192。差分支線預留一份差分檔及一份新包長度。解碼與重壓使用記憶體，這些限制不代表總記憶體上限。不同壓縮器輸出可能不同，最終摘要不符就改用原包。差分成功時不另寫入完整新包的塊快取，後續差分可使用新包本身。

## 產生與重驗

以下從原始碼目錄使用 PowerShell。範例位置對應獨立副本，其他工作樹須調整 `$base` 指向實際 M20 產物。測試環境使用[更新器固定依賴](../../scripts/requirements-m20-updater.txt)。兩版索引需已從可信管道確認。候選輸出及報告目錄請選新位置。

```powershell
$base = '..'
$a = '36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d'
$b = 'd702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923'
$c = '80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b'
$forward = @('--before', "$base/harborlight/packages", '--after', "$base/seawall/packages", '--before-pin', $a, '--after-pin', $b)
$reverse = @('--before', "$base/seawall/packages", '--after', "$base/foundry/packages", '--before-pin', $b, '--after-pin', $c)
python -B scripts/m20_build_delta.py @forward --output reports/unsigned
$linuxHome = (wsl -d Ubuntu --exec printenv HOME).Trim()
foreach ($name in 'seawall','foundry') {
    $pair = if ($name -eq 'seawall') { $forward } else { $reverse }
    & "$base/tuf-venv/Scripts/python.exe" -B scripts/check_m20_delta.py @pair --report "reports/$name-win.json"
    if ($LASTEXITCODE) { throw 'Windows transfer failed' }
    wsl -d Ubuntu --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" -B scripts/check_m20_delta.py @pair --report "reports/$name-linux.json"
    if ($LASTEXITCODE) { throw 'Linux transfer failed' }
}
python -B scripts/m20_delta_report.py
```

[產生器](../../scripts/m20_build_delta.py)驗證來源後只輸出可重建且小於原包的差分檔和 `candidate.json`，可重複指定 `--product` 和 `--platform`。檔案沒有簽章，不能直接由更新器信任。測試倉另在臨時目錄建置目標並以短期金鑰授權。[核對工具](../../scripts/m20_delta_report.py)比對兩平台測試摘要與八份本地差分候選。重跑後原始計時與報告摘要會改變，加入 `--write` 才更新摘要。
