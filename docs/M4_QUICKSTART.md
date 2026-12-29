# M4 · 濱海道路的原生擴充旅程

這份範例會編譯 C++ 道路幾何演算法，以 Blender 操作器 `mesh.b3d_road` 呼叫原生 DLL。它在獨立的 Blender 副本上加入新功能，保留原本的 `blender.exe`。完整 Blender 原始碼的編譯採用另一個設定 `release`。

## 一次重現

使用本機 Python 3.11、Git、可攜 Blender 4.5、Visual Studio 2022 的 x64 C++ 工具與 Windows SDK。在專案根目錄開啟 PowerShell。執行前確認使用可信任的本機來源及工具鏈，並保留足夠空間複製整份 Blender。

```powershell
Set-Location E:\BLENDER
.\b3d.cmd engine list --json
python scripts/m4_demo.py
```

預設輸出到 `demo/m4/extension`。若目錄已存在，腳本會在其中建立全新的 `run-*` 子目錄。首行列出本次目錄。所有通道變化都在本次的工作空間，舊專案保持原狀。

| 檔案 | 可核對的內容 |
|---|---|
| `compiler-error.log` | 刻意加入未宣告的 B3D_INTENTIONAL_ERROR，定位到 road.cpp |
| `01-intentional.patch`、`02-repair.patch`、`final.patch` | 錯誤、修正以及基準到候選的最終差異 |
| `cli.jsonl` | 各次獨立 CLI 的參數、退出碼、時間及回應 |
| `coverage.json` | 回退後從鎖定場景重新查得的操作器識別與 CLI 路徑 |
| `report.json` | 來源摘要、編譯及測試任務 ID、比較、通道歷史、背景渲染進度、輸出摘要 |
| `road.blend`、`preview.png` | 已保存的幾何與地景預覽。一般 Blender 可打開場景，不需載入擴充 |

## 切換期間的行為

1. 在 `Baseline` 建立立方體。複製[道路演算法與啟動橋接](../examples/engine/extension/)至工作樹，編譯有錯版本。工作空間仍使用原版。
2. 修正錯誤並將 `bend_gain` 由 0.5 改為 1.0。建置產生自己的建置識別碼，必須先完成 `city-node` 專項測試，直接啟用會被拒絕。兩個引擎分別讀取同一份立方體，核對原件相同、候選多出道路功能。
3. 原版場景啟動 96 幀的背景渲染。實際首幀落盤後才切換，候選接收新的 `Candidate` 場景。工作空間回退後，`Restored` 使用原版，對既有 `Candidate` 的新編輯仍鎖定原候選。報告保留通道切換前後的實際幀數。
4. 透過 `scene run` 在候選場景讀取 `api.coverage`，確認 `mesh.b3d_road` 的入口為 `mesh.road`。原版場景會明確拒絕該命令，候選場景建立 322 個頂點、160 個四邊形面。由另一程序以 `select faces` 讀回向上的面，總面積為 76.8 平方公尺，容差 0.0001 平方公尺。此項個別驗收獨立於一般能力表的全域 verified 標記。
5. 已驗證的候選在獨立背景程序產生相同參數的彎道網格。示範腳本沿實際頂點安放道路標線與景物，保存為另一份原生檔，這一步不會再啟用通道。

## 從另一個終端接手

以下以首次執行的目錄為例。重跑時把 `$out` 改為終端列出的路徑。

```powershell
$out = '.\demo\m4\extension'
$ws = Join-Path $out workspace
$report = Get-Content (Join-Path $out report.json) -Raw -Encoding utf8 | ConvertFrom-Json
$id = $report.candidate.build_id
.\b3d.cmd engine history --channel stable --workspace $ws --json
.\b3d.cmd engine inspect $id --workspace $ws --json
.\b3d.cmd engine source --engine coastal-road --diff --workspace $ws --json
.\b3d.cmd engine compare --engines "official,$id" --scene Baseline --workspace $ws --json
.\b3d.cmd scene inspect --scene Candidate --workspace $ws --json
.\b3d.cmd select faces --scene Candidate --name Coastline --direction up --workspace $ws --json
```

若要在鎖定候選的場景新增第二段道路，可以使用以下命令。每次建立新物件須給予不同名稱。

```powershell
.\b3d.cmd mesh road --scene Candidate --workspace $ws --name Bypass --length 24 --width 3.2 --segments 160 --bend 3.3 --location '[12,0,0]' --json
```

用 `engine inspect` 查詢候選可執行檔的完整路徑。在該副本使用 Blender 的操作搜尋輸入 `B3D Road` 即可重新生成幾何。開啟已儲存的原生場景只能取得當時保存的網格，不會自動重新計算道路。
