# 擴充系統與跨代理重用

規格草案。以下指令與格式是預期契約，尚未實作。目標是讓一個代理寫出的工具，在對話結束後，另一個只會使用 CLI 的代理仍能找到、理解、驗證並重用它。

## 1. 可登錄的成果

| 類型 | 內容 | 執行邊界 |
|---|---|---|
| 工具 `tool` | 一個具名操作、參數與輸出契約 | 透過 `tool.run` 提交 |
| 外掛 `plugin` | 多個操作、節點或 GUI 整合 | 各操作分開宣告，載入前檢查引擎相容性與信任 |
| 演算法 `algorithm` | 幾何、模擬或影像計算核心 | 由工具或世界節點以鎖定版本引用 |
| 工作流 `workflow` | 帶型別的輸入、相依步驟、輸出和失敗策略 | 展開成可檢視的任務圖 |
| 知識 `knowledge` | 操作筆記、案例、效能紀錄、適用條件與證據 | 僅供查閱，內容不自動執行、不授予權限 |

每個可執行套件都須提供可用 CLI 讀取的說明和輸入輸出結構。GUI 面板只是一種入口。若某個操作需要有視窗的引擎，CLI 仍可將任務送到相容的工作程序。沒有合適環境時，回報缺少的能力，不靜默切換實作。

## 2. 工具清單範例

下列 `manifest.json` 定義一個從道路中心線產生路面的工具。輸入指向工作空間資源，輸出由核心驗證後才可寫入場景。

```json
{
  "manifest_version": "1.0",
  "kind": "tool",
  "id": "city.road-surface",
  "version": "1.2.0",
  "description": "沿指定中心線產生固定寬度的路面網格",
  "entrypoint": "src/road.py:generate",
  "runtime": "python-worker",
  "requires": {
    "capabilities": ["curve.read", "mesh.create"],
    "packages": {"city.offset-curve": "2.1.0"}
  },
  "permissions": ["input.read", "output.stage"],
  "inputs": {
    "type": "object",
    "required": ["curve_id", "width_m"],
    "properties": {
      "curve_id": {"type": "string", "minLength": 1},
      "width_m": {"type": "number", "exclusiveMinimum": 0}
    },
    "additionalProperties": false
  },
  "outputs": {
    "type": "object",
    "required": ["mesh_id"],
    "properties": {"mesh_id": {"type": "string", "minLength": 1}},
    "additionalProperties": false
  },
  "deterministic": true,
  "examples": [{"curve_id": "curve_west", "width_m": 6}]
}
```

- `id` 採命名空間加名稱。核心操作名稱保留，套件無法改寫。版本採語義化版本，不同內容不得覆蓋既有同名同版。
- `entrypoint` 必須解析至套件內。清單解析、說明查詢與搜尋都不載入套件程式碼。未知主版、未知必要欄位語義、無法驗證的結構或無效範例，須在啟用前拒絕。
- `requires` 描述運行條件，`permissions` 描述要求的最小存取範圍。兩者都不構成授權。範例僅可讀取指定曲線的固定快照並產生暫存結果。
- `deterministic` 是作者宣告。須經固定輸入重跑比對，且不存在未建模的時間、網路或隨機來源，才可啟用跨任務快取。精度差異會影響結果時，將平台和運算後端納入快取鍵。

## 3. 從開發到重用

```powershell
b3d tool search "路面" --json
b3d tool create city.road-surface
b3d tool validate ./city.road-surface
b3d tool build ./city.road-surface
b3d tool test ./city.road-surface --fixture west
b3d tool register ./city.road-surface
b3d tool install city.road-surface@1.2.0
b3d tool inspect city.road-surface@1.2.0 --json
b3d tool run city.road-surface@1.2.0 --input ./road-input.json --async --json
```

1. 代理先搜尋已有工具。若功能不足，建立骨架、撰寫原始碼與最小案例。`west` 測例使用長 10 公尺的水平直線及平直端面，寬 6 公尺時路面面積應為 60 平方公尺，容許誤差 0.001 平方公尺。
2. 驗證器檢查清單、相依圖、範例及能力需求。建置與測例在隔離區執行，禁止直接修改使用者場景。程式碼、清單、測例、建置產物及報告以內容摘要互相連結。
3. `register` 將不可變版本加入本機登錄庫，不會對外發佈。`install` 在指定工作空間解析依賴並啟用。搜尋結果標示已登錄、已啟用、缺相依或權限不足。啟用後同步更新 `b3d search`、`b3d capabilities` 及工具專屬說明。
4. `road-input.json` 使用清單 `examples[0]` 的物件。CLI 將 `tool.run` 的參數正規化為工具 ID、確切版本及已驗證的輸入。非同步受理後回傳 `task_id`，可用 `b3d task get <task_id> --json` 查詢。受理僅表示任務已建立。
5. 核心固定輸入版本、執行工具、核驗輸出型別與實際網格，再依協作規則提交。結果紀錄含工具版本、依賴鎖摘要、輸入摘要、產物 ID 與提交後的 `revision`。版本識別值視為不透明字串。失敗時保留診斷，不發佈不完整網格。

## 4. 相依鎖定與升級

工作空間的擴充鎖檔記錄所有直接及間接相依的 ID、確切版本、來源、內容摘要、執行環境、引擎建置識別與所需能力。解析時偵測循環及版本衝突，列出造成衝突的依賴路徑。若兩個工具需要互斥版本，優先隔離執行環境。無法隔離時拒絕啟用並保留舊鎖檔。

| 階段 | 必要行為 |
|---|---|
| 規劃 | `b3d tool upgrade city.road-surface@2.0.0 --plan` 列出契約差異、新增權限、受影響世界節點和資料遷移 |
| 驗證 | 在副本測試代表性案例，對照輸出、執行耗時及峰值記憶體。破壞性遷移須保留舊資料快照 |
| 啟用 | 核對基準版本，原子切換登錄指向和鎖檔，僅讓新任務採用新版本。在途任務保留原鎖及產物 |
| 回退 | `b3d tool rollback city.road-surface --to 1.2.0` 還原相容鎖。已提交場景另以版本還原或重新生成處理，禁止直接覆寫後續人工修改 |

允許多個專案固定不同版本。任務重播時若找不到相同摘要，回報缺件清單，不以最新版替代。被鎖檔、快照或在途任務引用的產物不可回收。

## 5. 執行權限與隔離

實際權限取操作者既有授權、工作空間政策及清單請求的交集。CLI、GUI、腳本、巢狀工具和工作流共用同一檢查。工作流展開須先彙總權限，執行每一步時再檢查當前授權。新增權限缺少授權時回傳 `PERMISSION_DENIED` 及所需範圍，不提供透過旗標自行升權的路徑。

預設只提供唯讀輸入快照和獨立暫存目錄。建置腳本及測例也適用相同限制。網路、外部路徑、原生程式、修改宿主及寫入其他專案需分別授權。由作業系統等級的隔離機制和受控資料介面落實，單純另開程序不足以保證隔離。無法提供所需隔離時拒絕運行未受信任套件。需在 Blender 內載入的外掛應使用隔離引擎副本，直接載入使用者 GUI 需有對該內容摘要的明確信任。

資源管理器限制時間、記憶體與暫存容量。取消、失敗或權限撤銷時，停止後續步驟並清理無引用的暫存產物。依協作規則保留衝突候選與診斷，讀取時重驗權限。不可回滾的外部操作須獨立標示，禁止混入原子場景提交。

## 6. 工作流與知識

```powershell
b3d workflow inspect city.street --json
b3d workflow plan city.street --input ./district.json --json
b3d workflow run city.street --input ./district.json --async --json
b3d knowledge search "路面 接縫" --json
```

工作流必須宣告步驟 ID、鎖定操作、輸入來源、輸出映射、依賴、重試條件和提交邊界。例如對每個分區並行產生路面，再等相鄰分區到齊後檢查接縫。接縫檢查失敗時保留診斷，阻止該組產物發佈。規劃時拒絕循環依賴與不相容的輸出型別。取消父任務會停止尚未開始的子任務，已提交結果依各自的提交邊界處理。

知識條目記錄來源任務、作者、適用引擎與工具版本、測例、輸入規模、結果、限制及證據位置。搜尋依工作空間權限過濾，標出過期條目。當來源報告不可讀或已丟失時，標示證據不可用。代理可從知識條目找到重跑方法，必須另行明確提交執行請求。

## 7. 驗收情境

| 編號 | 操作 | 通過條件 |
|---|---|---|
| EXT-01 | 代理甲登錄並啟用範例，關閉對話後由代理乙搜尋並重跑 | 僅靠 CLI 取得契約及範例，得到符合面積誤差的網格，追溯至同一鎖檔 |
| EXT-02 | 傳入負寬度、循環依賴或同名同版異內容 | 分別指出參數、相依路徑或摘要衝突，現有版本及場景不變 |
| EXT-03 | 新版要求網路，從工具與工作流分別嘗試執行未獲授權的操作 | 兩條路徑均拒絕，無外部連線或場景提交 |
| EXT-04 | 執行中升級再回退 | 舊任務仍使用原版，新任務使用目前鎖定版本，後續人工修改仍在 |
| EXT-05 | 兩分區之一生成失敗後修復再執行 | 接縫檢查前不發佈成組成果，可重用未變更且已驗證的分區快取 |
