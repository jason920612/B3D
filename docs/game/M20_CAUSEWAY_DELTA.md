# Headland 至 Causeway 的實裝更新與回退

**八個安裝根均從 Headland `9a535727` 更新到 Causeway `b9b07bbf` 並回退成功。** 新版 16 個固定壓縮區塊沒有一個與前版相同，按原檔內容重組後，八包的實收量從 47,534,456 降至 28,581,809 位元組，節省 39.87%。[核對摘要](M20_CAUSEWAY_DELTA.json)記錄 90 次一般命令與兩次額外的 SDK 世界錯配驗證。

| 產品 | 完整下載位元組 | 差分下載位元組 | 實裝的 M8 場景檔數 |
|---|---:|---:|---:|
| Windows 玩家 | 4,083,204 | 3,489,436 | 2 |
| Windows 編輯器 | 22,160,537 | 6,610,471 | 2 |
| Windows 專服 | 2,153,322 | 1,763,551 | 0 |
| Windows SDK | 574,833 | 2,685 | 0 |
| Linux 玩家 | 5,976,174 | 5,527,241 | 2 |
| Linux 編輯器 | 9,490,242 | 8,715,686 | 2 |
| Linux 專服 | 2,748,367 | 2,470,048 | 0 |
| Linux SDK | 347,777 | 2,691 | 0 |

完整包與差分各用獨立的本機回送 HTTP 傳輸比對。兩條路徑都核對逐位元內容及清單，另將可攜更新器的實際請求和差分下載紀錄交叉驗證。數值只含產品或差分資料，不含 HTTP 標頭及信任中繼資料，不能推算外網延遲。

在兩平台 SDK 傳輸案例中，差分缺失、內容損壞或格式錯誤時，都取得已授權的完整包。損壞後補抓完整包的合計流量各為 Windows 577,518 與 Linux 350,468 位元組。若兩條路徑皆損壞，則回報 `INTEGRITY_ERROR`，拒絕發布成品並保留舊包。

## 驗收範圍

Windows x64 和同機 WSL2 Ubuntu x64 以原封 Headland 玩家包的原生安裝器、已核對的可攜更新器及臨時 TUF 測試倉執行。初始與目標版本分屬單世界和三世界集合。本機安裝器可在已驗證的兩份安裝副本間切換，完全不操作預覽通道。沒有重新烘焙 M8、執行圖形測試、使用正式簽章或向外部發行。

* 每種產品先安裝 Headland，核對清單及執行檔。拒絕主簽章錯誤的請求，未取得任何目標資料。從同一安裝根升級至 Causeway，核對每一個新包是否與獲授權的完整包逐位元一致，回退後再核對原路徑及程式摘要。
* 所有 Causeway 安裝清單都記錄 `coast`、`gate`、`lamp`，入口是 `coast`。兩平台的玩家與編輯器各安裝兩份 M8 世界檔，檔案摘要和內部世界 ID、版本均與索引一致。兩平台的專服與 SDK 只有世界清單，沒有場景檔。兩代 Headland 與 Causeway 的核對各自使用原版世界集合。
* 玩家操作採無視窗模式。在已安裝的 Headland 存下第 1,400 步，以 Causeway 讀取後另存進度，再用回退後的 Headland 讀回原檔。兩端四次皆在第 5,207 步返港，玩法終態摘要均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。另在新版各自存下三個世界的第 12 步，回退並重新啟用已安裝的新版，再各讀回至第 15 步。確認世界及版本未混用，保存副本未改寫，最後切回舊版。未要求舊版解析新增的 M8 存檔。
* 兩端另用隔離的 SDK 測試倉，短期簽章及整包摘要皆有效，但索引中 `lamp` 版本與包內清單不一致。兩次均回報 `EXECUTION_FAILED`，拒絕展開，既有安裝狀態摘要不變。這兩項額外命令以 `mismatch_checks` 分列。

## 重現

從專案根目錄執行。預設使用 `.runtime/m20`，可加 `--m20-root` 更換本地資料位置。輸入包括 `headland/packages`、`causeway/packages`、`headland/離線 測試/<平台>/player` 及 `delta-portable-5190ee4c/archives`。可攜包清單 SHA-256 為 `e34c801ac91036e20a48557edfafecddc6e8e381c285e042ba76075cafe3ee87`。各產品驗收都使用新的私人暫存目錄。

```powershell
$pin = '551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727'
$batch = 'causeway-' + [guid]::NewGuid().ToString('N')
$linuxHome = (wsl -d Ubuntu --exec printenv HOME).Trim()
foreach ($mode in 'portable', 'transport') {
    & .runtime/m20/tuf-venv/Scripts/python.exe -B scripts/check_m20_causeway_delta.py $mode --after-pin $pin --batch $batch
    if ($LASTEXITCODE) { throw 'Windows matrix failed' }
    wsl -d Ubuntu --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" -B scripts/check_m20_causeway_delta.py $mode --after-pin $pin --batch $batch
    if ($LASTEXITCODE) { throw 'Linux matrix failed' }
}
python -B scripts/m20_causeway_delta_report.py --after-pin $pin --batch $batch --summary ".runtime/m20/causeway-delta/$batch.json" --write
```

`portable` 執行實裝、切換、拒絕與回退，可另用 `--product` 檢查單一產品。`transport` 測量兩條下載路徑並注入 SDK 故障。原始報告位於 `.runtime/m20/causeway-delta`。只核對本輪結果時，使用 `python -B scripts/m20_causeway_delta_report.py --after-pin $pin`。該步交叉比對兩版索引、更新器、四份原始報告及摘要，不執行產品。
