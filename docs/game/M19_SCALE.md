# M19 多世界試玩與續跑

[M19-A02](M19.md) 驗收同一分支、同一批試玩在不同終端間能否共用額度、保留進度並阻止舊租約發布。操作遵守[並行執行](../PARALLEL_EXECUTION.md)的獨立提交規則。

## 由 CLI 接手

每個請求都可用 `python -m b3d execute --stdin --json` 傳送。以下為已初始化工作空間的第一個請求。

```json
{
  "protocol": "1.0",
  "request_id": "plan-1",
  "workspace": "ws",
  "branch": "main",
  "operation": "game.trial.plan",
  "targets": ["harbor", "orchard"],
  "parameters": {
    "suite_id": "lighthouse_layout_v1",
    "policy_id": "driver_rules_v1",
    "seeds": [7, 11, 19],
    "budget": {
      "max_instances": 2, "cpu_slots": 2, "memory_bytes": 268435456,
      "storage_bytes": 268435456, "max_ticks_per_case": 36000,
      "max_wall_seconds": 600, "page_size": 2
    }
  }
}
```

1. 從 `result.items` 取出全部 `trial_plan_id` 組成 `game.trial.run` 的 `targets`，並保存每個 `trial_id`。執行時用 `parameters={}`、`options={"async":true,"idempotency_key":"run-1"}`。保留回傳的 `task_id` 即可關閉提交端。同鍵同內容取得同一任務，同鍵不同內容回 `IDEMPOTENCY_CONFLICT`。重新呼叫 `plan` 會建立另一批獨立預算。
2. 另一終端用相同工作空間和分支執行 `task.get`，在 `parameters` 指定 `task_id`。另一個鍵若同時執行同一批，競爭者的工作終態為 `failed`，錯誤碼 `REVISION_CONFLICT`。只送部分計畫會得到 `INVALID_ARGUMENT`。
3. 用 `game.trial.inspect` 查詢 `trial_id`，例如 `parameters={"fields":["cases"],"cursor":0,"limit":1}`。將單一案例的 `active` 傳給 `game.trial.revoke` 的 `parameters.attempt_id`，目標為該世界的 `trial_id`。已撤銷代號的重送仍回 `revoked=true`，不影響後繼嘗試。已發布的有效代號無法撤回。
4. 用 `task.cancel` 取消整批，等待 `task.get` 回終態。已有部分發布為 `partial`，全未發布為 `cancelled`。取消、授予租約與發布以同一任務交易鎖排序。執行中的原生程序可在安全點返回，取消後不再發布新結果。
5. 用 `task.retry` 指定原 `task_id`。相同來源的並發重試共用一個新任務。它重新取得整批鎖，跳過已發布的案例，將上次派送者中斷留下的活動嘗試標為 `worker_lost`，以新的 `attempt_id` 與遞增的 `generation` 從頭試玩未完成局。舊任務收據及已發布的 `raw_digest` 保持不變。

## 額度與判讀

- 世界和種子沒有固定筆數上限。計畫持有一份成員摘要表。工作按世界與種子分頁展開，每頁至多 256 局。查詢案例頁預設 50 局，僅取 `cases` 可避免掃描全部回放。大量規劃仍受本機記憶體、檔案系統及請求大小限制。
- `slots` 取主機邏輯 CPU 數、`max_instances`、`cpu_slots` 與記憶體估算容許值的最小值。每局以 96 MiB 估算，單一派送池最多 64 局。這些是派送額度，未限制原生程序內部的執行緒數或實際常駐記憶體。視覺驗證仍為 `untested`。
- `metrics.deadline` 為首次派送取得批次鎖後訂出的 Unix 秒數。重試等待時間也計入，程序內用單調時鐘倒數。超時停止派送，未完成局顯示 `inconclusive / wall_budget`。收尾及產生報告仍需要時間。
- `metrics.bytes` 累計所有已發布案例 `result` 的標準化 JSON 位元組數，重啟時從案例重算。超過 `storage_bytes` 時停止寫入證據，未完成局依批次狀態顯示 `inconclusive / storage_budget`。計畫、嘗試紀錄、排程資料與暫存檔需另留磁碟空間。耗盡額度後若需增加預算，請另立計畫。
- `metrics.dispatches` 計首次及續跑派送，`peak` 是整批最高同時活動局數。`samples` 保留最近 512 筆，依序為 Unix 秒數、活動局數、結果位元組。查看案例成敗須讀取 `counts` 及 `reasons`，任務 `succeeded` 表示已交付報告。

## 驗收

```powershell
python -B -m unittest tests.test_m19_scale -v
python -B scripts/m19_scale.py --binary '.runtime/m20/breakwater/離線 測試/windows-x64/editor/.runtime/game/build/b3d-game.exe'
python -B scripts/m19_worlds.py --binary '.runtime/m20/breakwater/離線 測試/windows-x64/editor/.runtime/game/build/b3d-game.exe'
```

第一項使用替身測試 10,001 種子的規劃與分頁、極小儲存額度、派送中斷後超時、租約到期拒絕發布及計畫遭改動。第二項將 CLI 與指定原生宿主複製到新的 `.runtime/m19/scale-*` 目錄，使用獨立工作空間，輸出 `cli.jsonl` 及 `scale.json`。省略 `--binary` 時使用 `.runtime/game/build/b3d-game.exe`。

第三項以 65 個不同的世界和相同的種子 7 跑 `lighthouse_layout_v1`。每頁八局，分九頁，最後一頁只有一局。依序核對計畫、原生起始快照及試玩鎖的世界與種子，檢查案例、試玩、實例、結果摘要各自唯一，並重新計算證據大小。輸出 `cli.jsonl` 及 `worlds.json`。

2026-12-29 在 Windows x64 的實測使用宿主 SHA-256 `d94746595cd00a4e76f316fe54f502ed84f2801a994996e197cbfe3aa9ffdf9f`。55 個不同 CLI 程序涵蓋提交、競爭、查詢、撤銷、取消及續跑。兩世界各三個種子，首次取消保留一局，續跑完成六局。共六次發布、一次撤銷、一次取消，六份實例與案例識別碼均唯一。兩次派送共用截止時間，峰值兩局，終態活動局數為零。結果從 2,026,899 增至 12,212,393 位元組，與逐筆重新編碼加總一致。

同一宿主的 65 世界實跑全部通過，包含 33 個雨天與 32 個晴天配置。各局 5,195 至 5,270 ticks，並行峰值八局，結束時活動局數為零。65 局各發布一次，世界與種子均符合計畫，各項識別碼與結果摘要均無重複。實存結果 132,261,433 位元組。第一筆至最後一筆排程樣本相隔 83.48 秒，含 CLI 讀回及逐局驗證共 133.20 秒。此為單次功能驗收，未測定跨機器效能。
