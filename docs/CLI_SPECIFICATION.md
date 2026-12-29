# CLI 使用與開發規格

草案 0.1。以下是預期行為。機讀封包、共用欄位及退出碼以[操作協議 1.0](COMMAND_PROTOCOL.md)為準。實際可用功能由連接的引擎及工作空間決定。

## 1. 從空目錄開始

```powershell
b3d
b3d capabilities --json
b3d engine list --json
b3d workspace init demo --path ./demo --json
b3d session start --workspace demo --engine official --mode headless --json
b3d scene create --workspace demo --name Studio --json
b3d mesh cube --workspace demo --scene /scenes/Studio --name Block --size 2 --json
b3d view capture --workspace demo --scene /scenes/Studio --json
```

裸命令顯示版本、可探索的命令群組、最短操作範例與目前工作空間來源，不啟動 Blender。即使沒有專案或引擎，仍可讀取核心說明、列舉已安裝引擎及查明缺件。上述 `official` 代表已登錄的引擎別名。若未登錄，先用 `engine register --path <執行檔> --name official` 探測及記錄該版本。

- 工作空間由顯式 `--workspace` 或當前專案設定解析。`--branch` 預設為 `main`。首個場景建立於該工作空間的場景根容器，之後可使用結果中的永久 ID 取代範例路徑。
- `session list` 列出可用工作階段。`session start --mode gui` 建立視窗，`session attach <session_id>` 連接已配對的 GUI，`--session <session_id>` 指定操作環境。省略時由調度器依專案鎖及能力選擇，涉及特定未提交內容時必須明示工作階段。無適用環境則回報限制。
- `session detach` 只解除連接。`session close` 需有管理權並處理未保存內容。關閉 CLI 或取消任務不會關閉人類正在操作的視窗。

## 2. 如何讓新用戶端找到功能

| 呼叫 | 必須取得的資訊 |
|---|---|
| `b3d help mesh bevel` | 用途、前提、參數、單位、預設值、影響範圍、結果及常見錯誤 |
| `b3d search "倒角" --json` | 依名稱、說明或標籤搜尋，列出操作名、用途、提供者與可用狀態 |
| `b3d schema mesh bevel --json` | 操作名、CLI 映射、目標型別及數量、輸入輸出 JSON Schema、權限、讀寫影響、可用執行選項 |
| `b3d examples mesh bevel --json` | 前置資料、可代入的 CLI 與等價請求、預期可觀察結果 |
| `b3d capabilities --engine official --mode headless --json` | 實際建置、版本、各操作是否提供、前提是否滿足、有無授權及限制原因 |
| `b3d api coverage --engine official --json` | 原生識別、對應操作、所需模式、驗證狀態與尚缺項目 |

所有探索命令皆支援 `--json`，不修改專案。清單可分頁。名稱與參數從同一份登錄描述產生，含已啟用工具。未知命令回報 `INVALID_ARGUMENT` 及相近命令，已知但缺執行環境回報 `CAPABILITY_UNAVAILABLE`，授權不足回報 `PERMISSION_DENIED`。建議不得自動改寫呼叫。

## 3. 命令群組與原生覆蓋

下表是目標範圍。未實作項目不得列為已可用。每個操作都有唯一協議名稱，通常由命令詞以點連接，例如 `world build` 對應 `world.build`。簡寫以 `schema` 回傳為準。

| 範圍 | 命令群組 | 使用者可完成的操作 |
|---|---|---|
| 工作與組裝 | workspace、session、world、scene、collection、asset | 建立與搬移專案、連接引擎、規劃與建置世界、掛載、實例化、複製及追蹤引用 |
| 幾何與空間 | object、mesh、curve、sculpt、modifier、geometry、select、spatial | 變換、拓撲、曲線、雕刻、修改器、Geometry Nodes、選取、對齊與放置 |
| 表面與環境 | material、shader、texture、uv、light、camera | 編輯材質節點、貼圖、UV、場景照明、環境及相機 |
| 時間與模擬 | rig、animation、physics、particle | 綁定、權重、關鍵幀、約束、模擬、粒子及烘焙 |
| 交付 | render、composite、video、import、export | 影格與序列渲染、合成、剪輯、音畫同步、格式轉換及原生專案保存 |
| 觀察及版本 | inspect、query、view、validate、history、snapshot、branch、diff、merge、watch | 摘要、視圖、品質檢查、比較、合併、復原與訂閱 |
| 執行與資源 | execute、batch、task、resource | 提交請求、任務依賴、取消、重試及用量追蹤 |
| 自主開發 | api、script、tool、plugin、workflow、knowledge、engine | 原生資料與操作器、腳本、擴充、流程、歷史經驗、源碼建置、驗證和回退 |

以 `api describe`、`api get`、`api set`、`api call` 存取目前建置的原生屬性與操作器。操作器所需的區域、模式及活動物件由呼叫明確提供或由適配器按已宣告規則建立。`script run` 執行授權腳本，保留原始碼摘要。腳本與高階指令遵循相同的權限、隔離及版本規則。詳見[引擎](ENGINE_SYSTEM.md)與[擴充](EXTENSION_SYSTEM.md)。

## 4. 目標、選取與空間語意

```powershell
b3d inspect --target '/scenes/*/objects/Chair*' --fields id,name,bounds --limit 20 --json
b3d mesh cube --scene '/scenes/Studio*' --name Block --size 2 --async --json
b3d select faces --target obj_wall --direction up --tolerance 5 --space world --json
b3d mesh extrude --target obj_wall --selection sel_01 --distance 0.2 --json
b3d spatial place --target obj_vase --on obj_table --gap 0 --json
```

1. `--target` 與限定型別的 `--scene` 可重複。含萬用字元的路徑須按 shell 規則加引號。`*` 只匹配同一路徑段，`**` 匹配零至多層。每條命令依 schema 指定主要目標類型，`--on` 等參照物歸入參數。新建操作以父容器為目標。省略必要目標不代表全選。
2. 路徑以工作空間為根，識別碼按完整值解析。在固定快照合併命中集合並按永久 ID 去重。精確 ID 不存在回報 `NOT_FOUND`，萬用選取整體為空回報 `EMPTY_TARGET`。精確路徑有歧義時列出可讀候選 ID，停止寫入。篩選過程不得洩漏無讀取權的資源。寫入權限仍逐目標檢查。
3. `query --where` 只接受 schema 公布的欄位、型別相容的比較、括號及布林運算。例如 `'type == "MESH" and vertices > 100000'`。禁止任意程式求值。多次查詢需固定同一 revision 或使用伺服端游標。
4. `select` 產生選取識別碼，保存所屬資源、版本、拓撲與選取條件，不改變 GUI 選取。範例選中世界座標中法線與正 Z 軸夾角不大於 5 度的面。拓撲改變後不得沿用舊面序號，應回報 `REVISION_CONFLICT` 並要求重新選取。
5. 長度預設公尺，角度預設度，幀使用場景時間基準。適配器依場景設定轉換。`spatial place --on` 預設保持水平位置與旋轉，沿世界負 Z 方向尋找目標底面中心下方最近的有效支撐面，使底部保留指定間距。找不到支撐面或放置後穿透時回報失敗並保留原姿態。支撐面的幾何及變換均屬讀取集合。

## 5. 觀察、協作及交付

- `inspect --detail summary` 預設提供 ID、類別、名稱、狀態及版本。可按 `--fields` 取特定屬性，`--limit` 與 `--cursor` 分頁。幾何大檔使用產物參照。
- `view capture --scene city_main` 預設在臨時視角框住可見內容，使用透視、實體模式與 512 × 512 像素。可指定 `--camera` 或 `--angles front,top,perspective`，兩者互斥。模式包含線框、深度、法線、輪廓、材質及渲染。每個場景與視角各有可追溯產物，`--contact-sheet` 另附縮圖索引。不可移動正式相機或修改使用者視窗。
- `validate mesh` 檢查非流形邊、退化面、重合點等。`validate scene` 可檢查穿透及缺失引用。結果分開列出已執行、未支援與跳過的檢查，含容差、問題數、受影響 ID 及位置。檢查完成且發現問題時仍可成功回傳 `valid:false`。無法完整判斷且尚未發現問題時為 `valid:null`。修復另行提交。
- `diff` 比較指定版本，`branch create` 建立分支，`merge --plan` 預覽雙方差異，`history undo` 對指定操作產生反向變更。`snapshot restore` 先建立供比較的分支。`watch --json` 以分支游標續讀，`task watch <task_id> --json` 以任務序號續讀。兩種來源不可混用。衝突處理見[協作規格](COLLABORATION.md)。

## 6. 執行形式及批次邊界

單次命令、`execute --file request.json` 及 `execute --stdin` 正規化為同一份請求。後兩者各接收一個完整封包，禁止混入其他操作旗標。`--base-revision` 映至 base_revision，`--idempotency-key`、`--async`、`--atomic` 分別映至 options 對應欄位。`--json` 控制呈現，不改變執行結果。

`batch run --file jobs.json --async --json` 將以下檔案內容作為 `batch.run` 的參數。每步的 id 在批次內唯一，after 為上游步驟清單，未列依賴可同時執行。

```json
{
  "steps": [
    {"id":"a","operation":"world.build","targets":["city"],"parameters":{"plan_id":"plan_01"}},
    {"id":"b","operation":"world.build","targets":["forest"],"parameters":{"plan_id":"plan_02"}},
    {"id":"c","operation":"view.capture","targets":["city_main"],"parameters":{},"after":["a"]}
  ]
}
```

假定兩座世界及主場景已存在。步驟繼承外層工作空間、分支及執行選項。c 讀取 a 的輸出版本，獨立於 b。目標身分於受理時固定，相依輸入由上游已驗證成果補足。多個上游改寫同一輸入且無明確順序時拒絕。提交前檢查步驟 ID、相依關係、各操作 schema 和原子性限制。預設按目標獨立發布，`--atomic` 要求整組可暫存，發布前下游僅讀批次內候選。詳見[並行執行](PARALLEL_EXECUTION.md)。

`execute --stream` 讀取逐行完整請求，依 request_id 關聯回覆。每行獨立，前後行不構成依賴，不能靠行號推斷完成次序。需要依賴或共同提交時用 batch。非同步受理後使用 `task get` 查狀態，只有 `succeeded` 表示所有要求均達成。讀取失敗任務的查詢仍可正常退出。

## 7. 可驗收案例

| 編號 | 輸入條件 | 可觀察結果 |
|---|---|---|
| CLI-01 | 空目錄、無 Blender，執行裸命令及 capabilities | 可讀核心說明和缺件資訊，未啟動引擎或建立場景 |
| CLI-02 | 同一操作者透過旗標、檔案與 stdin 提交相同建模要求並使用同一冪等鍵 | 三次回傳同一任務 ID，每個目標只新增一份模型 |
| CLI-03 | 三個場景符合萬用路徑，另列其中一個 ID。受理後再加第四個場景 | 恰有三個目標各執行一次，第四個不參與 |
| CLI-04 | 桌面 Z 為 0.75 公尺，花瓶底高 2 公尺，無障礙，間距 0.02 公尺 | 放置後瓶底 Z 為 0.77 公尺，水平位置與旋轉不變，桌面不變 |
| CLI-05 | 對兩個場景取三個角度並要求縮圖表 | 回傳六個視角產物及一份對照表，每格可定位來源版本、場景和相機 |
| CLI-06 | 串流依次傳入有效查詢、破損 JSON、有效查詢 | 兩個成功封包、一個含第 2 行資訊的錯誤封包，退出碼 8，stdout 無診斷文字 |
| CLI-07 | 上例批次 a 失敗、b 成功，採獨立提交 | c 未執行並註明由 a 阻擋，b 保留，總任務為 partial |
