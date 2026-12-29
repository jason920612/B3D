# M2 批次建置與本機調度

## 快速開始

從專案根目錄執行 `python scripts/batch_demo.py`。示範以外接 Blender 建立兩座城市，獨立規劃後共同發布。預設工作空間在 `demo/m2/batch/workspace`。已有輸出時另建子目錄，實際位置見終端紀錄。報告 `report.json` 包含任務 ID、資源預算、觀測峰值、版本及原生檔位置。

在示範工作空間再規劃兩座城市，即可使用多目標指令。以下為 PowerShell 範例。

```powershell
$ws = '.\demo\m2\batch\workspace'
.\b3d.cmd resource inspect --workspace $ws --json
.\b3d.cmd resource configure --workspace $ws --slots 2 --ram-mb 4096 --cpu-threads 8 --json
$a = (.\b3d.cmd world plan harbour --workspace $ws --set population=300 --json | ConvertFrom-Json).result.plan_id
$b = (.\b3d.cmd world plan garden --workspace $ws --set population=500 --json | ConvertFrom-Json).result.plan_id
$job = (.\b3d.cmd world build --target harbour --target garden --plan-id $a --plan-id $b --atomic --async --workspace $ws --json | ConvertFrom-Json).result
$page = (.\b3d.cmd task get $job.task_id --workspace $ws --limit 1 --json | ConvertFrom-Json).result
$page
if ($page.next_cursor) {
    .\b3d.cmd task get $job.task_id --workspace $ws --limit 1 --cursor $page.next_cursor --json
}
```

每個目標依序配一個計畫。多個終端可依任務 ID 查詢同一次工作。查詢成功僅表示已取得狀態，請確認 `status` 及各步驟結果。另可用 `task list` 查詢批次及單獨任務。明細預設每頁 50 筆，順序按受理時的拓撲序固定，工作狀態按讀取時更新。

## 排定拍攝與建置順序

使用 `batch run --file jobs.json --async --atomic --idempotency-key demo-001`。檔案為下列格式，請改用尚未執行的計畫 ID。旗標與前例一樣需要指定工作空間。

```json
{
  "steps": [
    {"id":"a","operation":"world.build","targets":["harbour"],"parameters":{"plan_id":"plan_a"}},
    {"id":"b","operation":"world.build","targets":["garden"],"parameters":{"plan_id":"plan_b"}},
    {"id":"photo","operation":"view.capture","targets":["harbour_main"],"parameters":{"angle":"top"},"after":["a"]}
  ]
}
```

- 每步選一個明確目標，同批每個世界最多建置一次。`after` 必須引用同批步驟，不能循環。拍攝須直接依賴同一世界的建置，從該步驟產物取景，可用 `perspective`、`front`、`top`。上游失敗時，受阻的下游標記 `DEPENDENCY_FAILED`。
- 同一工作空間以冪等鍵重送相同批次會回到原任務。修改步驟或提交方式須換新鍵。計畫內容和目標身分在受理時固定，建置及發布另檢查版本、缺件和資產綁定。
- 預設成功一項就發布一項，混合成功與失敗或取消時為 `partial`。要求 `--atomic` 時，結果先暫存。發布時重新核對每份原生場景、預覽及拍攝結果的檔案大小與 SHA-256，在同一 SQLite 交易內完成所有版本更新。任一項失敗回滾整組，未發布的檔案可能仍在任務目錄，但不會出現在世界清單。
- 批次從 `running` 進到 `succeeded`、`failed`、`cancelled` 或 `partial`。明細另含 `waiting` 等待上游、`queued` 等待派送、`staged` 等待原子發布。
- `task cancel` 以批次 ID 停止尚未發布的工作，已發布的結果保持可見。`task retry` 以舊批次 ID 建立新批次，沿用已成功上游，只重試其餘步驟。版本衝突須先取得新計畫。

## 執行邊界

每個工作空間預設有兩個程序槽，派送時讀取主機可用 CPU、RAM、磁碟及有效租約。每個程序估算 512 MiB 記憶體及 128 MiB 可用磁碟，主機另保留 512 MiB 和 256 MiB 餘裕。這是軟性派送預算，實際大型場景可能需要更多。減少配額不會強制結束執行中的工作。若沒有工作可釋放資源且無法派送，任務會回報 `RESOURCE_EXHAUSTED`，調整後可重試。

背景程序定期更新 60 秒租約。工作完成、查詢或新任務到達時推進佇列，過期工作標為 `WORKER_LOST`，舊程序不能提交。請用 `task retry` 明確重試。工作清單在受理時整份驗證並寫入資料庫，結果分頁讀取。單機版未提供跨工作空間的全主機配額、GPU 調度、跨機派送或常駐自動重試服務。

## 驗收證據

| 驗收 | 執行方式及結果 |
|---|---|
| 真實 Blender | [示範程式](../scripts/batch_demo.py) 驗證兩個背景程序、一次共同發布、每頁一項及獨立終端冪等重送 |
| A09 | [批次測試](../tests/test_batch.py) 使用受控引擎和真實 SQLite。兩組各 100 個世界、每頁 7 筆、峰值 2 槽。最後一項遭其他操作者發布時，獨立模式成功 99 項，原子模式本批次發布 0 項 |
| 事件與候選 | [流程測試](../tests/test_batch_flow.py) 驗證資源不足、下游取景、缺檔、同大小內容變更、原子回滾及只重試拍攝 |
| 輸入及預算 | [依賴圖](../tests/test_batch_graph.py) 與 [資源測試](../tests/test_resources.py) 覆蓋長鏈、循環、配置和資源限制 |
