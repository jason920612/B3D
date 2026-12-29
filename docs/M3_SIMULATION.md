# M3 · 從第 72 幀接續模擬

本機求解器可算出一組球的反彈軌跡，將結果保存於工作空間，之後再寫入任意一個 M3 場景。球可在工具建立的路面上跳動，但需要明確指定水平地板高度。求解器不會自動推算場景碰撞網格，也不處理球與球之間的碰撞。

## 完整示範

在專案根目錄執行 `python scripts/sim_demo.py`。腳本啟動獨立 CLI 程序，從[兩球設定](../examples/simulation/bounce.json)開始，讓橙色球在第 73 幀獲得額外向上速度。結果保存於 `demo/m3/simulation`。已有資料時，另建新執行目錄。

本機本次驗收成果位於 `demo/m3/simulation/verified`。早期測試曾發現指定影格取景錯誤，修正後再次執行，確認兩版第 80 幀有 16,088 個像素的通道差值超過 0.15。重開兩版共 480 個原生位置樣本，最大距離誤差低於 1.24 × 10⁻⁷ 公尺。第 72 幀續算與從頭計算的模擬誤差為 0。

| 檔案 | 用途 |
|---|---|
| before.blend、after.blend | 比較原始及修改後的可編輯動畫，各有 120 幀 |
| before.png、after.png | 以相同攝影機觀察兩版的第 80 幀 |
| impulse.json、solver.json | 輸入變更和更換求解器的可重跑設定 |
| report.json | 記錄引擎建置、求解器、軌跡摘要、檢查點、相機及原生動畫取樣誤差 |

## 自己跑一次

以下 PowerShell 工作流在新目錄建立一般場景。也可改用已有工作空間和場景，省略兩個建立步驟。純計算與比較不需要啟動 Blender。

```powershell
$ws = ".\motion-demo"
.\b3d.cmd workspace init motion --path $ws --json
.\b3d.cmd scene create --name Stage --workspace $ws --json
$source = ".\examples\simulation\bounce.json"
$a = (.\b3d.cmd sim run --file $source --workers 2 --workspace $ws --json | ConvertFrom-Json).result
.\b3d.cmd sim inspect --run-id $a.run_id --frame 72 --workspace $ws --json
.\b3d.cmd sim bake --scene Stage --run-id $a.run_id --workspace $ws --json
```

首次寫入會新增球體、材質和位置關鍵幀。幾何單位為公尺，球心位置採 Z 軸向上。兩次寫入都設定時間軸起訖、幀率和當前影格，並將場景定位到起始幀。若場景已存在同名物件，可傳 `--existing` 替換其所有位置關鍵幀。這會保留既有幾何、縮放、旋轉和材質。請使用無父物件的球體，或先將軌跡換算為父系座標。寫入使用場景交易，`--base-revision` 可鎖定來源版本。來源紀錄 `source.provenance.simulation` 會保存模擬 ID、求解器版本及軌跡摘要。

```powershell
$config = Get-Content $source -Raw | ConvertFrom-Json
$config.bodies[0] | Add-Member -NotePropertyName impulses -NotePropertyValue @(@{frame=73; delta_v=@(0,0,5)})
$patch = Join-Path $ws "lift.json"
$config | ConvertTo-Json -Depth 10 | Set-Content $patch -Encoding UTF8
$b = (.\b3d.cmd sim run --file $patch --previous $a.run_id --workspace $ws --json | ConvertFrom-Json).result
$c = (.\b3d.cmd sim run --file $patch --workspace $ws --json | ConvertFrom-Json).result
.\b3d.cmd sim compare --left $b.run_id --right $c.run_id --workspace $ws --json
.\b3d.cmd sim bake --scene Stage --run-id $b.run_id --existing --workspace $ws --json
.\b3d.cmd sim list --limit 10 --workspace $ws --json
```

指令也接受 JSON 封包。`sim.run` 的 `parameters.config` 可直接承載設定，不能同時指定 `file`。`sim.list` 按新增順序由新至舊，透過 `--cursor` 接續讀取。`sim.inspect` 回傳完整的有效輸入與運算環境，指定影格後會增加每顆球的位置和速度。

## 求解與失效規則

| 參數 | 說明 |
|---|---|
| fps、start、end、checkpoint_every | 預設每秒 24 幀、1 至 120 幀，每 24 幀保存一次，最後一幀也保存 |
| solver | 預設 ballistic 在每一幀內依常加速度解析計算落地與反彈，symplectic 則使用每幀八個子步的半隱式 Euler |
| gravity、floor、seed | 加速度三維向量、全域水平地板 Z 值及整數種子。現有兩個求解器沒有隨機力，種子仍參與輸入版本比對 |
| bodies | 至少一顆球。每顆都有唯一 name、球心 position、初速 velocity、正值 radius、外觀 color（#RRGGBB）及可選的獨立 floor |
| restitution、damping | 反彈速度比例在 0 至 1 之間。阻尼非負，單位為每秒，於每步結束時將速度乘以 exp(−damping / fps) |
| impulses | 逐球設定陣列，每項含 frame 及三維 delta_v，同幀合併為一項。進入該幀的積分前施加速度增量，若指定起始幀則直接作用於初速 |

輸入前綴、求解器版本和已保存狀態均吻合才可接續。改變橙色球第 73 幀的衝量時，橙色球從第 72 幀續算，另一球可重用至第 120 幀。改變求解器後兩球都從起點重新計算。單純改色不影響力學結果。這項快取縮短動力學重算區間，寫入 Blender 時仍會重建完整位置關鍵幀。

每筆 `run_id` 對應一份不可變的完整紀錄。`digest` 僅計算按球名排序的軌跡。重跑的 ID 可不同而摘要相同。多程序僅分配互相獨立的球體，並依球數、工作程序要求及本機 CPU 容量限制並行數。軌跡和檢查點保留於工作空間資料庫，目前會在記憶體中組裝完整結果。

## A08 判定

固定設定的一個和兩個程序須產生相同軌跡摘要。比較兩版時需要相同球名集合、起訖影格和幀率。`sim.compare` 分別列出位置與速度各分量的最大絕對誤差，預設數值容差為 1e-10，並指出首個超界影格。示範另以 Blender 重新開啟兩版檔案，逐影格量測兩球的實際位置，三維距離誤差須不超過 1e-5 公尺。可從[示範程式](../scripts/sim_demo.py)核對驗收方式。
