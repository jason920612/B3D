# 在 Windows 上建立第一座城市

這份 M1 指南會建立一座 1,000 人的城市，接著擴建為 1,200 人。每次成功建置都會產生可編輯的 Blender 場景和 PNG 預覽。西區第一棟樓的藍色外牆來自[城市定義](../examples/city/world.json)的 `overrides`，可用來檢查重建是否保留手工指定的值。

## 1. 確認本機環境

在 PowerShell 中進入專案目錄。使用 Python 3.11 以上版本，無須安裝第三方 Python 套件。從此目錄執行時，`python -m b3d` 和 `.\b3d.cmd` 共用同一入口。

```powershell
Set-Location E:\BLENDER
python --version
.\b3d.cmd capabilities --json
.\b3d.cmd engine list --json
```

確認 Blender 的 `available` 是 `true`。本機可攜版位於 `.runtime\blender\blender.exe`。若使用其他安裝位置，可在目前 PowerShell 中指定執行檔，再重查引擎。這不會修改系統設定。

```powershell
$env:B3D_BLENDER = 'D:\Tools\Blender\blender.exe'  # 改成實際路徑
.\b3d.cmd engine list --json
```

**想先看完整結果？** 執行 `python scripts/demo.py` 會自動建置並驗證多個版本，輸出 `before.png`、`preview.png`、`city.blend` 和 `report.json`。預設寫入 `demo`，已有該目錄時另建子目錄。若只想逐步體驗，直接從下一節開始即可。

## 2. 初始化工作空間並查看計畫

以下指令使用獨立的練習目錄。請在同一個 PowerShell 依序執行。輔助函式會檢查 CLI 是否接受請求，並取出 JSON 的 `result`，不用手動複製任何 ID。

```powershell
$ws = Join-Path $HOME 'B3D-City-Lab'
.\b3d.cmd workspace init city-lab --path $ws --json

function Invoke-City {
    $reply = .\b3d.cmd @args --workspace $ws --json | ConvertFrom-Json
    if (-not $reply) { throw 'B3D 沒有回傳 JSON' }
    if (-not $reply.success) { throw ($reply.error | ConvertTo-Json -Depth 6) }
    $reply.result
}

$plan = Invoke-City world plan city --file examples/city/world.json
$plan.plan_id
$plan.summary
$plan.conflicts
```

規劃只保存候選版本。若有衝突，先檢查目標與覆寫。沒有衝突時才執行下一段。

## 3. 建置並找出成果

```powershell
$first = Invoke-City world build city --plan-id $plan.plan_id
$first.summary
$first.artifacts.blend
$first.artifacts.preview
```

預期有 10 棟樓、10 段路和 1,000 位居民。可在 Blender 開啟 `blend` 路徑，或先查看 `preview` 圖片。若要手動編輯，建議另存副本。M1 不會自動將 GUI 內的編輯寫回生成規則。

## 4. 擴建並追蹤背景任務

沿用已提交的來源，只改人口。查看計畫時，舊場景仍可讀取。加上 `--async` 後會先取得任務識別碼。

```powershell
$next = Invoke-City world plan city --set population=1200
$next.affected
if ($next.conflicts) { throw '請先處理覆寫衝突' }
$job = Invoke-City world build city --plan-id $next.plan_id --async
$job.task_id
do {
    Start-Sleep -Seconds 2
    $task = Invoke-City task get $job.task_id
    $task.status
} while ($task.status -in 'queued','running')
if ($task.status -ne 'succeeded') { throw ($task | ConvertTo-Json -Depth 6) }
```

背景任務受理成功後仍可能執行失敗，應以 `task get` 的終態為準。若換終端或換 AI 接手，回到專案目錄，用相同的工作空間路徑即可列出已保存的任務與城市。

```powershell
Set-Location E:\BLENDER
$ws = Join-Path $HOME 'B3D-City-Lab'
.\b3d.cmd task list --workspace $ws --json
.\b3d.cmd world list --workspace $ws --json
$city = (.\b3d.cmd inspect --target city --workspace $ws --json | ConvertFrom-Json).result
$city.summary
$city.buildings | Where-Object id -eq 'city/west/homes/lot-01'
$city.artifacts.preview
```

預期東區增加兩棟樓，總數為 12 棟。西區第一棟的 `facade` 仍是 `blue`。若需額外的俯視圖，可從已保存的場景重新拍攝。

```powershell
.\b3d.cmd view capture --scene $city.scene_id --angle top --workspace $ws --json
```

## 5. 檢查有衝突的規劃

```powershell
.\b3d.cmd world plan city --set population=0 --workspace $ws --json
.\b3d.cmd world list --workspace $ws --json
```

空城沒有可套用藍色外牆的第一棟樓。計畫會指出衝突，已提交的 1,200 人版本仍然保留。若遇到 `REVISION_CONFLICT`，先檢查其他操作者的修改，再以最新版本重新規劃。

目前範圍是本機背景建置與範例城市算子。可用操作以 `capabilities` 為準。[開發計畫](ROADMAP.md)中的多人即時編輯、自訂引擎編譯及跨機調度屬於後續工作。
