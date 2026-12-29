# 操作協議 1.0

[JSON Schema](../schemas/protocol.schema.json) 定義請求、成功及失敗封包。各操作另有輸入輸出結構，透過 `schema` 取得。[城市對話樣本](../examples/city/protocol.json) 是六個依序配對的封包與一個獨立衝突回覆。為方便檢視，樣本外包陣列，不可整份提交執行。樣本只展示必要結果，查詢還可傳回完整統計。

## 傳輸

- 本機 CLI 將旗標、JSON 檔、stdin 轉成同一請求。UTF-8，禁止重複物件鍵、非有限數字及隱式字串轉型。輸出 `--json` 時 stdout 僅一個封包，進度及診斷寫 stderr，禁止互動提示。
- `execute --stream` 使用逐行 JSON，每行一個請求。依 request_id 配對，回覆可亂序，格式錯的單行不影響其餘行。無法解析時服務產生追蹤 ID，附行號。輸入結束後回完所有已接收請求才結束。
- `watch --json` 亦逐行，每行成功 result 含事件來源、序號、類型及資料。無事件時允許心跳，不推進序號。重連以來源和最後已確認序號續讀。事件與請求的串流分離。
- 用戶端與服務先協商共同協議版本。1.0 封包外層封閉，新增欄位須協商新版本。結果物件內的可選擴充欄位容許舊讀者忽略。無共同版本回傳 `UNSUPPORTED_PROTOCOL` 及支援清單。

## 封包欄位與執行規則

| 欄位 | 規格 |
|---|---|
| protocol、request_id | 必填。1.0 使用字串。ID 由呼叫端提供或 CLI 生成，用於關聯及診斷。重送去重另用冪等鍵。 |
| operation、parameters | 必填。名稱為小寫點分形式，參數為物件，無參數傳空物件。未知操作或參數須回報可查詢的 schema 名。 |
| workspace、branch | 由旗標或明確設定的本地專案解析。預設分支 main，缺工作空間且非全域操作則失敗。不讀取其他操作者的 GUI 焦點。 |
| targets | 一個或多個穩定 ID 或選取式。操作 schema 決定資源類別及是否必要，新增操作的目標為父容器。解析後記錄實際 ID。 |
| base_revision | 依先前讀取變更時沿用原值。直接操作省略時由核心固定當下快照。計畫內含版本，外層若指定須相同。 |
| options | async、atomic、idempotency_key、limit、cursor。預設同步，跨目標獨立，單一世界一次建置整體提交。明示不支援的組合直接拒絕。 |
| success | true 時必有 result，false 時必有 error。非同步成功指已持久受理。查詢失敗任務本身也能成功，呼叫者必須檢查 result.status。 |

操作者由已驗證的程序或連線身分取得。任何參數皆不得自行指定更高權限。路徑以 CLI 啟動目錄為準，輸入檔先讀取並固定內容及相對依賴，送往其他節點時以內容參照傳遞。執行端不得把用戶端路徑當成本機路徑重讀。

## 核心操作的最小契約

| 操作 | 請求 | 成功結果 |
|---|---|---|
| capabilities | 可篩選 engine、mode | operations、限制與實際版本 |
| world.plan | targets 指世界 ID，file 指定候選來源或採用現有來源，set 依參數宣告取型 | plan_id、base_revision、affected、pending、conflicts、estimated_cost。未知成本為 null |
| world.build | 同一世界及 plan_id，不接受額外 set | 非同步回 task_id、status。完成後能查 revision、scene_id、summary |
| task.get | task_id，可分頁 | 狀態、計數、時間、結果或診斷。見[任務狀態](PARALLEL_EXECUTION.md) |
| view.capture | 場景目標及視角、尺寸、模式 | 每張圖的 artifact_id、來源 revision、相機、尺寸、格式及可讀位置 |
| inspect | 目標、fields 或 detail | items、revision、next_cursor。無下一頁時為 null |

城市樣本按每個分區的五個節點與一個全域光源計算，共 11 個工作單元。這裡的 `counts.succeeded` 包含確認可重用的單元，實際重新求值的節點數另計。其他算子可依分區或時間範圍採用不同切分方式。

計畫屬於產生時的工作空間、分支與目標。不同身分可在具備執行及讀取權限時接手。過期、來源不可取得或依賴變動時須拒絕並說明重規劃範圍。同一世界的 world_revision 或鎖定依賴變更時必須重新規劃。無關版本變更按讀寫集判斷。多個世界各自有計畫，由 batch 組合，禁止把同一 plan_id 套往其他世界。

## 退出碼與錯誤復原

| 碼 | 情況與代表錯誤 | 下一步 |
|---|---|---|
| 0 | 指令成功或非同步受理 | 長任務繼續追蹤 |
| 2 | INVALID_ARGUMENT、UNSUPPORTED_PROTOCOL、EMPTY_TARGET | 檢查欄位、版本與選取式 |
| 3 | NOT_FOUND、CAPABILITY_UNAVAILABLE | 查詢資源或更換執行模式 |
| 4 | PERMISSION_DENIED | 顯示缺少的能力與範圍，停止自動重試 |
| 5 | REVISION_CONFLICT、PLAN_EXPIRED、IDEMPOTENCY_CONFLICT | 重新讀取、比較或規劃 |
| 6 | RESOURCE_EXHAUSTED、WORKER_LOST、WAIT_TIMEOUT | 查詢原任務，確認可安全重試 |
| 7 | EXECUTION_FAILED、CANCELLED | 讀取失敗單元與已保存成果 |
| 8 | PARTIAL | 同步獨立提交部分成功，僅處理未成功單元 |

失敗必含 code、message、retryable 與 details。若已建立任務，details 含 task_id。同步部分成功以失敗封包傳回已成功及未成功項目參照。串流全部成功返回 0，混合結果返回 8，全部失敗取輸入順序第一個錯誤碼。工作者回報的錯誤須過濾憑證和未授權路徑。
