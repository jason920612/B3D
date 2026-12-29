# M3 一般場景與多步建模

一般場景可在沒有城市生成規則的情況下從空白開始。每次成功寫入會保存新的 Blender 原生檔。物件使用公尺、Z 軸朝上，名稱與永久 ID 都可透過場景清單查閱。

## 用兩個終端接續同一個場景

在專案根目錄開啟 PowerShell。用新目錄執行以下指令，先建立一個空場景。

```powershell
$ws = '.\studio-work'
.\b3d.cmd workspace init Workshop --path $ws --json
$start = (.\b3d.cmd scene create --workspace $ws --name Studio --json | ConvertFrom-Json).result
```

第二個終端只需要知道工作空間路徑。用查到的場景版本作為提交基準，將兩個方塊放在相鄰位置，並拍攝正視圖。

```powershell
$ws = '.\studio-work'
.\b3d.cmd scene list --workspace $ws --json
$prior = (.\b3d.cmd scene inspect --scene Studio --workspace $ws --json | ConvertFrom-Json).result
@'
[
  {"operation":"mesh.cube","parameters":{"name":"Low","dimensions":[1,1,0.5],"location":[0,0,0.25]}},
  {"operation":"mesh.cube","parameters":{"name":"High","dimensions":[1,1,1.5],"location":[1.3,0,0.75]}},
  {"operation":"render.image","parameters":{"angle":"front","width":640,"height":360}}
]
'@ | Set-Content -Encoding utf8 "$ws\blocks.json"
$r = .\b3d.cmd scene run --workspace $ws --scene Studio --base-revision $prior.revision --file "$ws\blocks.json" --json | ConvertFrom-Json
if (-not $r.success) { throw $r.error.message }
$r.result.artifacts.blend
$r.result.results[2].path
.\b3d.cmd scene inspect --workspace $ws --scene Studio --revision $prior.revision --json
```

同一名稱不能再次建立。重跑範例請用新的工作空間。場景名稱最長 63 個 UTF-8 位元組，接受字母、數字、空格、底線、點與連字號，第一個字限文字、數字或底線。尾碼 `_main` 保留給舊有城市場景。

## 步驟與查詢

| 命令 | 行為 |
|---|---|
| `scene create --name Studio` | 建立空場景。可同時傳入步驟，整組寫成第一版 |
| `scene run --scene Studio` | 在同一個背景 Blender 程序裡，依序套用一個或多個操作 |
| `scene inspect --scene Studio` | 回傳已保存的物件、影格範圍、相機、來源、每步結果、原生檔位置與摘要。可用 `--revision` 取回此場景的特定歷史版本 |
| `scene list` | 列出工作空間內的一般場景，包含每個場景的最新版本與檔案位置。城市請用 `world list` |

建立及執行時，可用 `--file` 指向 UTF-8 JSON 陣列或只含 `steps` 陣列的物件。協議請求可直接傳 `parameters.steps`。兩種輸入擇一。每步指定 `operation` 和 `parameters`。可選的步驟 `targets` 只適用支援物件目標的操作，若同時給 `name`，兩者要指向同一識別字串。整份請求的 `targets` 指一個一般場景。可由不同終端對不同場景同時執行。

`source.parent_revision` 可沿著同一個場景追溯前一版，`source.steps` 記錄本次操作。工具和模擬器提交的額外來源收在 `source.provenance`。引擎版本及建置摘要在 `source.engine`。只讀取景、匯出或量測不推進場景版本，產物位置從本次的 `results` 取得。純讀取產物不隨場景快照攜出。

## 衝突與失敗

整組寫入前檢查步驟結構，任一步在 Blender 中失敗都不會取代舊版本。錯誤細節內的 `step_index` 從 0 算起。已啟動的程序使用獨立設定與暫存目錄。若同一場景先被其他人發布，提交會收到 `REVISION_CONFLICT`，保留本次候選檔並回報路徑。其他場景的變動不阻擋本次工作。

工作空間中的原生檔是版本依據。在 GUI 手動修改時請另存副本。原檔遺失或內容遭變更時，讀取與後續寫入會回報 `MISSING_DEPENDENCY`。一般場景目前使用背景 Blender 執行，沒有啟用 M2 城市範例的即時 GUI 欄位同步。

## 驗收

以 `$env:B3D_TEST_BLENDER=1` 和 `python -m unittest tests.test_studio` 驗證一次提交、歷史版本、同場景競寫、巢狀目標、原件變更及多步失敗。實機測試會建立網格、重開並驗證物件 ID，接著讓第二步讀取不存在的物件，確認上一版完整保留。
