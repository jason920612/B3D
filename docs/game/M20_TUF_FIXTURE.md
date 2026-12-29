# M20 本機 TUF 測試倉

這組資料專供離線更新驗收。每次執行都在系統暫存目錄建立新倉，四個角色各自產生一次性 Ed25519 金鑰。私鑰只用於本次程序，不輸出、不加入產品。根有效三小時，一般中繼資料有效兩小時。測試群組共用同一份根，重新產生後應另用新的用戶端狀態目錄。切勿將測試根當作正式發行身分。

先準備 `.runtime/m20/{graphics,harbor,beacon}/packages` 三組既有的 Windows 和 Linux 八包及各自的 `index.json`。工具逐一核對複本的長度和 SHA-256，來源不會被改寫。下列 PowerShell 範例使用獨立 Python 環境。

```powershell
python -m venv .runtime/m20/tuf-venv
$py = ".runtime/m20/tuf-venv/Scripts/python.exe"
& $py -m pip install "tuf==7.0.1" "securesystemslib[crypto]==1.6.0" "cryptography==51.0.1" "urllib3==2.8.1"
$fixture = & $py scripts/m20_tuf_fixture.py --mismatches | ConvertFrom-Json
$fixture.root
$fixture.repositories
```

先以 `$fixture.root` 的 `bootstrap/root.json` 作為本輪信任起點，依序把倉路徑交給更新器。每倉有 `metadata/` 和 `targets/`，採用一致快照。索引的 TUF 目標名稱是 `index.json`，封裝使用索引的 `filename`。磁碟檔名帶有摘要前綴。

| `$fixture.repositories` 的欄位 | 版本 | 驗收結果 |
|---|---|---|
| `graphics`、`harbor`、`beacon` | 1、2、3 | 依序接受，保留同一用戶端狀態再選 `harbor` 會拒絕降代 |
| `unsigned`、`invalid` | 4 | timestamp 分別缺簽與簽署後變動，均須拒絕 |
| `expired` | 4 | timestamp 簽章有效但已過期，須拒絕 |
| `wrong_size`、`wrong_digest` | 4 | 加上 `--mismatches` 時才產生。Windows 玩家包的已簽長度或雜湊與原索引不一致，須拒絕 |

額外兩倉的中繼資料具有有效簽章，請分別使用獨立快取驗證，避免同版快取影響結果。Python 測試可直接呼叫 `create_fixture(mismatches=True)`，以 `try/finally` 在測試結束後執行 `shutil.rmtree(fixture["path"])` 清理該次自建暫存目錄。

本機以官方 TUF 7.0.1 的 `Updater` 及只讀本機檔案的擷取器依序驗過前三倉，各九個目標逐位元符合來源。缺簽與無效簽章回報 `UnsignedMetadataError`，過期回報 `ExpiredMetadataError`，降代回報 `BadVersionNumberError`。四次拒絕後快取中的 timestamp 仍是第 3 版。這項檢查只涵蓋本機測試倉。
