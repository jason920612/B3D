# M3 · 從自訂網格到場景重建

工具作者以 JSON 定義頂點及面生成公式。另一個只知道工作空間位置的 AI 即可搜尋、取得輸入契約與範例，再將工具產生的網格提交至自己的 Blender 場景。工具不依賴原作者的對話或 Python 程式。

## 立即驗證

在專案根目錄執行 `python scripts/tool_demo.py`。程式建立新工作空間，每個操作都透過獨立 CLI 程序提交。第一次執行會寫入 `demo/m3/tools`，之後建立新子目錄。使用 [道路工具](../examples/tools/road/manifest.json) 與 [雙分區工作流](../examples/tools/road/workflow.json) 的完整驗證包括以下項目。

- 發現並啟用 1.2.0，形成 10 公尺長、6 公尺寬的四段路面。原生 Blender 重開確認有十個頂點、四個四邊面，總面積為 60 平方公尺，容差 0.001 平方公尺。
- 將路面升高半公尺並登錄為 1.3.0。升級後利用舊 run_id 在新場景重建，確認網格、相依鎖和 1.2.0 相同，再回退啟用指標。
- 驗證兩段路面的接縫頂點重合。場景可反查來源、版本及輸入。要求網路能力的版本從工具與工作流兩個入口都會遭拒，原生檔摘要及場景版本不變。

## 自訂一個工具

以下 PowerShell 範例使用空白工作空間和新工具目錄。每個 CLI 都可在不同終端使用相同路徑接續。

```powershell
$ws = Join-Path $PWD 'my-tools'
.\b3d.cmd workspace init my-tools --path $ws --json
.\b3d.cmd tool create design.tile --path "$ws/tile" --workspace $ws --json
.\b3d.cmd tool test "$ws/tile" --workspace $ws --json
.\b3d.cmd tool register "$ws/tile" --workspace $ws --json
.\b3d.cmd tool install design.tile@1.0.0 --workspace $ws --json
.\b3d.cmd tool search tile --workspace $ws --json
.\b3d.cmd tool inspect design.tile --workspace $ws --json
.\b3d.cmd scene create --name Floor --workspace $ws --json
```

工具清單中的 `examples[0]` 為可執行輸入。以下用標準輸入傳遞物件，避免不同終端的 JSON 引號規則影響數值。

```powershell
$request = @{
  protocol = '1.0'
  request_id = 'tile-01'
  workspace = $ws
  operation = 'tool.run'
  targets = @('design.tile')
  parameters = @{ input = @{size = 3}; scene = 'Floor'; name = 'Tile' }
}
$result = ($request | ConvertTo-Json -Depth 10 -Compress | .\b3d.cmd execute --stdin --json | ConvertFrom-Json).result
$result.mesh.area
$result.publication.artifacts.blend
.\b3d.cmd tool history --workspace $ws --json
.\b3d.cmd tool replay $result.run_id --workspace $ws --json
```

`tool.run` 與 `tool.replay` 省略 scene 時只計算網格並記錄重播資料。指定既有場景時另經 scene.run 相同的場景服務建立新版本，舊檔保持可讀。重播至同一場景時需給新物件不同名稱。history 保存的是計算成功的輸入，最終發布是否成功以 publication 及 scene.inspect 為準。

## 公式與版本

`tool.create` 建立可直接編輯的 manifest.json，不覆蓋同名檔。調整 program 即可改變幾何。公式中的索引 i 從 0 開始。頂點座標以公尺表示，面由三個或四個頂點索引組成。

| 欄位 | 可用值 |
|---|---|
| vertex_count、face_count | 常數、輸入參數名稱或運算公式 |
| vertex | 三個求值後的座標，可引用 i |
| face | 三個或四個求值後不重複的有效頂點索引，可引用 i |
| 二元公式 | 例如 `["*", "size", ["%", "i", 2]]`。支援 +、-、*、/、%、min、max |
| 一元公式 | sin、cos、floor、abs、sqrt。三角函數採弧度 |

每個工具至少輸出一個非退化面。單次工具至多十萬個頂點與十萬個面，公式深度上限 24，總節點上限 512，公式節點數乘頂點與面數中較大者不得超過四百萬。清單及工作流檔案各限 1 MiB。

`tool.validate` 檢查格式與公式，`tool.build` 回傳標準化清單及摘要，`tool.test` 將範例連續執行兩次比對網格。註冊內容不可原地修改，變更公式後須提高版本號。升級可先執行 `tool upgrade design.tile@1.1.0 --plan`，核對權限與版本差異，再移除 --plan 並帶上 --base-revision。用 `tool rollback design.tile --to 1.0.0` 恢復先前的啟用版本。以上操作均應指定 --workspace。

## 工作流與權限

用 `workflow inspect` 讀取 JSON 定義。透過 `workflow.plan` 或 `workflow.run` 的 parameters 提供 `file` 及 `input`，例如檔案 `examples/tools/road/workflow.json` 和 `{"width_m":6}`。先啟用 `city.road-surface@1.2.0`。每一步可讀取常數、`{"input":"width_m"}`、上游 `{"from":"west.area"}`，亦可指定 after。seams 比對左段最後兩個與右段最前兩個頂點，容差預設 0.001 公尺。

目前工作流依相依順序同步求值，上限 256 步，頂點與面總數合計最多四十萬。失敗時不發布任何步驟。修復後重試可重用通過摘要檢查的快取。指定 scene 時才將全組網格一次寫入同一個場景版本。

執行環境僅支援 `mesh-v1` 的有界數值公式。允許 input.read、output.stage 和 mesh.create。相依套件鎖定確切版本和內容摘要，納入權限檢查。程式不載入任意 Python、外掛或網路內容。P10 未實作任意外部程式執行、非同步工具排程、知識庫或與 GUI 的外掛整合。[長期擴充規格](EXTENSION_SYSTEM.md)的其他格式仍屬設計目標。
