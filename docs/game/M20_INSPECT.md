# M20 發行候選查詢

`game.release.inspect` 在目前工作空間及分支內唯讀查詢。目標須完整列出該發行組的世界。以下以單世界 `coast` 為例，`$new` 和 `$old` 分別取自兩次 `game.release.build` 的 `result.release_id`，`$ws` 指向該工作空間。

```powershell
python -m b3d schema game.release.inspect --json
python -m b3d game release inspect coast --workspace $ws --release-id $new --json
python -m b3d game release inspect coast --workspace $ws --release-id $new --section sources --limit 20 --json
python -m b3d game release inspect coast --workspace $ws --release-id $new --compare-release-id $old --json
```

只傳 `release_id` 時沿用原始回覆。完整 `index` 含相容表、產物摘要和版本鎖，`reports` 為這份候選的所有驗證紀錄，`channels` 為相同世界集合的通道事件。未建立歷史時後兩欄是空陣列，查詢不會建立歷史資料庫。

## 分頁讀取

傳入 `section` 後，回覆含 `release_id`、`section`、`items`、`total`、`next_cursor`。每頁預設 50 筆，`limit` 允許 1 到 200。最後一頁的 `next_cursor` 是 null。比較時另回傳 `compare_release_id`。

| section | 每列內容 |
|---|---|
| `packages` | 該版索引中的產品、平台、建置、檔案名稱、大小、摘要及內容分塊 |
| `sources` | 依序列出 `plan`、`world`、`package`、`tool` 或 `input` 紀錄。可由基準 revision、封裝腳本摘要及選用 M19 驗證鎖，追到世界版本、封裝摘要、建置工具和各輸入檔的 SHA-256。來源取自固定計畫與索引，不讀取如今的建置目錄 |
| `compatibility` | 以 `field`、`value` 列出網路握手、存檔與回放版本，保留未提供資料的 null |
| `reports` | 該候選的歷次檢驗，按寫入順序排列，包含失敗、缺測與阻擋原因 |
| `channels` | 同世界集合的通道事件，依通道、代次排列。每個通道的最後一筆是目前指向，包含前一版、操作及對應報告摘要 |
| `diff` | 必須給 `compare_release_id`。由舊版到 `release_id` 比較索引、封裝及包內檔案，未變更項目不列入。單給比較版本也會選用此區段 |

以下一次讀完驗證歷史。若要換成差異查詢，將 `--section reports` 改為 `--compare-release-id $old`。

```powershell
$query = @("game", "release", "inspect", "coast", "--workspace", $ws,
           "--release-id", $new, "--section", "reports", "--limit", "10", "--json")
$cursor = $null
do {
    $page = if ($cursor) { python -m b3d @query --cursor $cursor } else { python -m b3d @query }
    $reply = $page | ConvertFrom-Json
    if (!$reply.success) { throw ($reply.error | ConvertTo-Json -Depth 8) }
    $reply.result.items
    $cursor = $reply.result.next_cursor
} while ($cursor)
```

游標綁定工作空間資料路徑、分支、候選、比較版本與區段。歷史查詢另綁定該區段的筆數及最新紀錄。若其他操作者追加紀錄，或改變查詢條件，續查回 `PLAN_EXPIRED`，應從第一頁重讀。格式不符的游標、沒有指定區段的分頁及不同世界集合均回 `INVALID_ARGUMENT`。

## 判讀差異

- `kind=index` 保留變動欄位的 `before`、`after`，包括世界、相容性和說明欄位。
- `kind=package` 依產品及平台列出前後封裝、清單和建置摘要。新增或移除的那一側以 null 表示缺席。
- `kind=file` 指出相對路徑與 `added`、`removed`、`modified`。清單紀錄保留大小、模式、元件及 SHA-256，包含 `notices/provenance.json` 等附件。

每次讀取差異均重新核對兩側封裝與包內清單，不展開到檔案系統，也不執行包內程式。分頁限制回覆筆數，沒有減少每頁校驗的檔案量。封裝遭破壞時回 `EXECUTION_FAILED`，仍可用原始查詢讀取索引及過去的驗證報告。查詢不會補登驗證、授予發行資格或切換通道。

## 驗收

`python -m unittest tests.test_m20_inspect -v` 已於 Windows x64 通過兩項測試。第一項驗證既有欄位、空歷史、無效目標及參數拒絕。第二項使用已建置的 Windows `b3d-server.exe` 和 `b3d-install.exe`，在暫存工作空間建立兩份候選，核對來源與握手檔差異、CLI 續頁、歷史新增後游標失效、封裝及計畫損壞拒絕，並確認既有通道紀錄不變。若缺少這兩個執行檔，第二項會標明略過。此檢查未執行伺服器或安裝程式。
