# M8 多世界資產編譯

用 `b3d schema game asset compile --json` 查閱完整契約。`parameters.oneOf` 列出兩個互斥選項。沿用 `sources` 時，每個世界編譯同一組固定來源。使用 `sources_by_world` 時，每個鍵是世界 ID，每個值是非空來源陣列，可各自選擇不同資產、修訂及變換。鍵集合須與 `targets` 完全相同，漏列、多列、同時傳入兩種來源或完全未提供都會在派送前回報 `INVALID_ARGUMENT`。

## 一次編譯不同來源

以下 PowerShell 範例假設工作區 `islands` 已經匯入 `dock` 和 `tower`。先以 `game.asset.inspect` 固定這次要讀的兩個修訂，再將兩個世界放入同一任務。

```powershell
$east = b3d game asset inspect --workspace islands --target dock --json | ConvertFrom-Json
$west = b3d game asset inspect --workspace islands --target tower --json | ConvertFrom-Json
$sources = @{
  east = @(@{ asset_id='dock'; revision=$east.result.items[0].revision })
  west = @(@{ asset_id='tower'; revision=$west.result.items[0].revision })
} | ConvertTo-Json -Compress -Depth 5
$job = b3d game asset compile --workspace islands --target east --target west --workers 2 --sources-by-world $sources --idempotency-key islands-build-01 --async --json | ConvertFrom-Json
b3d task get $job.result.task_id --workspace islands --limit 1 --json
```

也可使用 `b3d execute --stdin --json` 傳入完整請求。大量世界可用標準輸入避免命令列長度限制。以下示意中的摘要須換成實際匯入修訂。

```json
{
  "protocol": "1.0",
  "request_id": "compile-islands",
  "operation": "game.asset.compile",
  "workspace": "islands",
  "branch": "main",
  "targets": ["east", "west"],
  "parameters": {
    "workers": 2,
    "sources_by_world": {
      "west": [{"asset_id": "tower", "revision": "REPLACE_WITH_TOWER_REVISION"}],
      "east": [{"asset_id": "dock", "revision": "REPLACE_WITH_DOCK_REVISION"}]
    }
  },
  "options": {"async": true, "idempotency_key": "islands-build-02"}
}
```

## 排程、結果與復原

- `workers` 預設 1，可設為 1 到 64。工作池只保留有限的待執行工作，世界數不受此上限限制。請求與最終報告仍會佔用與目標數成比例的空間。每個世界各自套用 `storage_bytes`。並行時 `peak_python_bytes` 量測同一程序中重疊工作的記憶體峰值，不能加總為批次用量。
- 回覆 `items` 嚴格依照 `targets` 排序。指定 `workers` 或 `sources_by_world` 時另有 `metrics.workers`、`succeeded` 和 `failed`。每個世界獨立發布。混合成敗回報 `PARTIAL`，同步呼叫可從 `error.details.items` 取得逐項結果及 `error.details.task_id` 取得任務 ID。全部失敗時以目標順序中第一筆錯誤作為總錯誤碼。
- `task.get` 於任務完成後回傳 `items`。把 `next_cursor` 傳給同一任務的 `--cursor` 取得下一頁，直到游標為空。工作仍在排隊或執行時，請稍後再查。
- 相同冪等鍵與相同輸入沿用原任務。要求取消後，`task.retry` 只重送可確認未提交的世界，並同步縮減逐世界來源。已發布的結果保留。來源不存在等內容錯誤應修正後只對失敗世界發出新請求並使用新鍵。
- `estimate`、`private`、`portable`、`release`、`proxies` 等設定由整批共用。`package_path` 仍限單一世界且須啟用 `release`。

執行 `python -B -m unittest discover -s tests -p test_m8_batch_compile.py` 可驗收不同來源、個別失敗、冪等重送、分頁、取消後重試、共享快取與並行上限。測試使用本機 glTF 固定輸入及 Python 作者端，不依賴 Blender 或原生遊戲編譯。
