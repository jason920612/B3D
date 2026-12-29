# Seawall 至 Headland 的八包差分與回退

**兩平台八包都使用可攜更新器完成差分升級和回退。** 從 Seawall `489a94d4` 升級至 Headland `9a535727` 時，新版 16 個壓縮區塊與舊版 14 個區塊都不相同。按檔案重用後，八包共少傳輸 18,969,676 位元組，省下 41.48%。詳見[核對摘要](M20_HEADLAND_DELTA.json)與[玩家更新及存檔結果](M20_HEADLAND_UPDATE.md)。

| 平台與產品 | 完整包位元組 | 差分位元組 |
|---|---:|---:|
| Windows 玩家 | 3,864,616 | 3,269,860 |
| Windows 編輯器 | 21,830,834 | 6,274,207 |
| Windows 專服 | 1,996,802 | 1,606,742 |
| Windows SDK | 574,435 | 2,481 |
| Linux 玩家 | 5,602,334 | 5,150,749 |
| Linux 編輯器 | 8,924,879 | 8,145,594 |
| Linux 專服 | 2,589,935 | 2,309,614 |
| Linux SDK | 347,575 | 2,487 |
| 合計 | 45,731,410 | 26,761,734 |

八個可攜安裝案例的差分實收量均與獨立傳輸測試一致。兩端玩家從第 1,400 步接續舊存檔，升級及回退後都在第 5,207 步完成。舊包缺失或等長損壞時可改用完整包。主簽章無效時會拒絕所有目標請求。

在兩平台 SDK 傳輸測試中，差分缺失、內容損壞或已簽署但無法重組時都能取得已授權的完整包。傳輸中損壞後補抓完整包會多花流量，Windows 實收 576,916 位元組，Linux 350,062 位元組。若連完整包也損壞，兩端皆回報 `INTEGRITY_ERROR`，拒絕發布成品並保留舊包。

## 驗收方法

Windows x64 與同機 WSL2 Ubuntu x64 使用同一份已固定摘要的 Seawall、Headland 索引。每一種產品都先以傳輸模組從測試倉取得完整包，再從獨立快取以舊包及一筆獲授權的差分資料重組。兩條路徑都比對伺服器實收請求、檔案長度、整包位元組與逐檔清單。量測值是回送 HTTP 的封裝或差分回應內容，未計標頭、索引及 TUF 中繼資料。測試使用短期簽章，未連線正式服務。

接著從 Windows ZIP、Linux tar.gz 解開可攜更新器，核對可攜包清單、產物及執行檔。各安裝根均由原封 Seawall 安裝器管理，依序完成初裝、狀態檢查、無效主簽章拒絕、差分更新、版本檢查、回退及再次檢查。原生安裝器切換前會執行產品的能力查詢。核對兩版均可辨識且清單有效，回退後恢復相同的原路徑與程式摘要。未驗證執行中專服交接、編輯器的所有編輯功能或 SDK 模組相容性。

## 重現

從專案根目錄執行。使用 Windows 及 WSL 的測試倉 Python 環境。兩端皆需 `.runtime/m20` 下的 `seawall/packages`、`headland/packages`、Seawall 原封解壓玩家與 `delta-portable-5190ee4c/archives`。可用 `--m20-root` 指向其他產物根目錄。

只有核對既有結果時，執行 `python -B scripts/m20_headland_delta_report.py`。需要本機 `.runtime/m20/headland-delta` 的四份原始報告。原批次 `headland` 保留當時的 `matrix.py` 摘要。新批次改記[八包驗收腳本](../../scripts/check_m20_headland_delta.py)的實際摘要。[彙整工具](../../scripts/m20_headland_delta_report.py)預設核對 [M20_HEADLAND_UPDATE.json](M20_HEADLAND_UPDATE.json) 的玩家證據，可用 `--player-report` 指定另一份玩家報告。

若要完整重跑，使用新批次名及獨立摘要檔。

```powershell
$pin = '8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975'
$batch = 'headland-' + [guid]::NewGuid().ToString('N')
$linuxHome = (wsl -d Ubuntu --exec printenv HOME).Trim()
foreach ($mode in 'portable', 'transport') {
    & .runtime/m20/tuf-venv/Scripts/python.exe -B scripts/check_m20_headland_delta.py $mode --after-pin $pin --batch $batch
    if ($LASTEXITCODE) { throw 'Windows failed' }
    wsl -d Ubuntu --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" -B scripts/check_m20_headland_delta.py $mode --after-pin $pin --batch $batch
    if ($LASTEXITCODE) { throw 'Linux failed' }
}
python -B scripts/m20_headland_delta_report.py --batch $batch --after-pin $pin --summary ".runtime/m20/headland-delta/$batch.json" --write
```

`transport` 測試雙平台四種產品的傳輸與 SDK 異常處理。`portable` 執行專服、編輯器、SDK 的可攜版驗收。彙整時核對四份原始報告與玩家報告。拿掉 `--write` 可再次核對剛寫入的摘要。
