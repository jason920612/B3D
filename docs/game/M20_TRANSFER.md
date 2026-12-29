# M20-A07 分塊下載與續傳

`b3d/m20_transfer.py` 接收已由信任流程認證的單一封裝紀錄。呼叫者必須先驗證索引和發行身分，選定正確的產品與平台。傳輸模組只取得並核對封裝，不持有簽署憑證、不解壓、不啟動程式，也不切換安裝版本。

## 呼叫方式

```python
from b3d.m20_transfer import fetch

result = fetch(row, url, cache / "chunks", cache / "archives" / row["artifact_id"],
               max_bytes=available_bytes)
```

- `row` 包含整包 SHA-256 `artifact_id`、位元組數 `size`、`filename` 及依偏移遞增的 `chunks`。每塊有 `offset`、`size`、`sha256`。偏移從零開始、連續且不重疊，每塊至多 4 MiB，總長須與整包相同。
- `url` 為完整單檔 URL，使用 HTTPS 及系統信任的憑證。僅允許回送 IP 或映射到 127.0.0.1 的 `localhost` 使用 HTTP。拒絕轉址、嵌入帳密、片段、目錄跳脫、反斜線和非明確路徑。檔名接受原始名稱及 TUF 一致快照的 `<artifact_id>.<filename>`。路徑片段限英數字及 `_~.+-`，不以網址拼接本機路徑。
- `cache` 為呼叫者專用的區塊目錄，檔名只用區塊 SHA-256。可在不同包之間共用。目的地須指定單檔完整路徑；不得與區塊項目重疊。拒絕路徑中的連結及 Windows 接合點。請使用私人本機儲存空間，呼叫者管理寫入者互斥及快取回收。
- `max_bytes` 是本次新增檔案資料的上限，單位為位元組。預估為一份組裝檔加上需要寫入的不同缺塊總長。已驗證的現成目的檔只讀核對，不需要額外預算。檢查另比對磁碟可用空間，沒有預留實體磁區。不涵蓋後續解壓、安裝、檔案系統配置單位或其他程序同時使用的空間。

## 中斷及發布

1. 每次呼叫都重新驗證快取區塊的長度與 SHA-256。同摘要的重複區塊只需下載一次。快取損壞視為缺塊，不先清除舊資料。
2. 每個缺塊請求一個 `Range: bytes=start-end`，只接受與請求及整包長度完全相符的 `206 Content-Range`。服務直接回覆 `200` 時，沿用當次完整回應。若帶 Range 的請求收到 `400`、`405`、`416` 或 `501`，改送一次不帶 Range 的 GET。完整下載也逐塊核對。已讀完並通過摘要的區塊才會同步寫入及原子替換快取副本。
3. 收到中斷錯誤後，用同一可信紀錄、快取與目的地重試。保留已驗完整區塊，半塊從頭重取。沒有自動無限重試。若伺服器不支援 Range，重試仍可能傳輸整份封裝。
4. 重新讀取、逐塊核對後組裝到目的目錄的私人暫存檔。同步檔案並重新從磁碟檢查整包長度與 SHA-256。Windows 使用不覆蓋既有檔案的改名操作，Linux 以同一檔案系統的硬連結發布後移除暫名。已有相同內容則重用，若有其他內容則保留原件並回覆衝突。只有完整成功的封裝才交給後續展開流程。

## 結果及錯誤

成功回傳 `artifact_id`、`size`、`destination` 及以下計量。失敗拋出 `B3DError`，在 `details` 保留當時的計量。網路中斷及部分短暫伺服器錯誤會標示 `retryable=true`。

| 欄位 | 定義 |
|---|---|
| `mode` | `preflight` 預檢、`range` 取缺塊、`full` 完整回應、`cache` 全快取組裝、`existing` 目的地已驗證 |
| `requests`、`request_log` | 實際請求數、各請求的 Range 和 HTTP 狀態。不記錄查詢字串 |
| `downloaded_bytes` | 實際交給模組的內容位元組，含完整回退與中斷前收到的半塊，不含 HTTP 標頭 |
| `reused_bytes`、`reused_chunks` | 原先已快取或同包重複的邏輯內容。完整回退可能仍從網路收到這些資料 |
| `downloaded_chunks`、`cached_bytes_written` | 通過核對後新寫入的不同區塊數與位元組數 |
| `invalid_chunks`、`required_bytes`、`elapsed_ms` | 預檢中損壞的快取塊數、額外檔案空間需求及本次呼叫耗時 |

`INVALID_ARGUMENT` 代表分塊表或參數無效。地址、憑證或連結不符限制時回覆 `PERMISSION_DENIED`。預算不足回覆 `RESOURCE_EXHAUSTED`。回應區間、編碼、長度或摘要不符回覆 `INTEGRITY_ERROR`。目的地異版回覆 `REVISION_CONFLICT`。找不到遠端檔案回覆 `NOT_FOUND`，連線中斷或其他 I/O 問題回覆 `EXECUTION_FAILED`。

## 真實封裝與回送 HTTP 實測

`.runtime/m20/transfer/win.json` 和 `.runtime/m20/transfer/linux.json` 各記錄 11 個情境及另外一個整包摘要不符案例，兩端全部通過。使用已固定索引的 beacon 封裝中分塊最多的 `b3d-editor-windows-x64.zip`，共 19,762,084 位元組、五塊，SHA-256 為 `64e5001ab2209d0702014c479f4c4c7b1d77613ec276e59ae249df8b66d52e2b`。Windows 和 WSL Ubuntu 使用同一份資料做傳輸對照，沒有在 Linux 執行 Windows 編輯器。

| 情境 | 兩端結果 |
|---|---|
| 冷快取預算比需求少一位元組 | 需求 39,524,168 位元組，在第一個 HTTP 請求前拒絕 |
| 第二塊傳到一半關閉連線 | 兩次請求共收到 6,291,456 位元組。保留第一塊 4,194,304 位元組，目的檔不存在 |
| 使用同一快取重試 | 只請求後面四個區間，共 15,567,780 位元組，整包與原件完全相同 |
| 目的地已就緒或另由完整快取重組 | 各零次請求，皆驗證整包 |
| 刻意損壞第一塊 | 一次請求補回 4,194,304 位元組，其餘四塊不重傳 |
| 忽略 Range、拒絕 Range | 前者一次 GET 取完整包，後者先回 416，再一次 GET 取完整包 |
| 錯誤 Content-Range、錯誤區塊、轉址、錯誤整包摘要 | 均拒絕發布，轉址無後續請求 |

`tests/test_m20_transfer.py` 另驗證同塊去重、跨封裝重用、完整回應中斷再續傳、路徑與 URL 限制、既有檔案和並行發布。WSL Ubuntu 八項通過，Windows 七項通過，因測試帳號無建立符號連結權限跳過一項。

```powershell
python -m unittest discover -s tests -p test_m20_transfer.py
python scripts/m20_transfer_check.py --report .runtime/m20/transfer/repeat-win.json
wsl -d Ubuntu --exec python3 -m unittest discover -s tests -p test_m20_transfer.py
wsl -d Ubuntu --exec python3 scripts/m20_transfer_check.py --report .runtime/m20/transfer/repeat-linux.json
```

可用 `--index` 與 `--index-sha256` 指定其他已信任的測試索引。測試需至少兩個不同區塊，且被挑選的封裝各塊摘要均不同。每次使用新報告檔名。

本次僅驗證本機回送 HTTP 的實際連線與斷線，不代表遠端 HTTPS、外部簽署、安裝失敗回復、斷電耐久性或對抗同權限程序替換目錄已通過。傳輸紀錄中的耗時限當時的本機測試環境，未據此設定正式差分下載效能門檻。
