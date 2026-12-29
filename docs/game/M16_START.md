# M16 原生 CPU 光傳輸與比較

在燈塔遊戲內可觀察 [Windows 玩家 DXR 日光陰影](M16_PLAYER_DXR.md)。若要讓動畫角色的陰影隨骨架移動，請用[雙世界骨架日光預覽](M16_SKIN_DXR.md)。下列離線驗證命令可獨立使用。

從專案根目錄執行下列命令。獨立建置包含 M7 視圖與 M16，跨模組的資產或分區查驗另啟用 assets、world。測試各自寫入獨立目錄，不修改原始場景。

```powershell
./scripts/build_game.ps1 -Modules advanced -BuildDir .runtime/m16/check -Target b3d-game
$exe = '.runtime/m16/check/b3d-game.exe'
python scripts/m16_reference.py --exe $exe
python scripts/m16_trace.py --exe $exe
python scripts/m16_pages.py --exe $exe
python scripts/m16_temporal.py --exe $exe
python scripts/m16_temporal.py --exe $exe --full
```

驗證 M11 降級時，建置 `-Modules advanced,lighting`，再對該執行檔跑 `python scripts/m16_reference.py --exe $exe --lighting`。

一般 CLI 請先按 [模組接入](../../game/EXTENDING.md) 建置至預設位置。下列操作可在已初始化的工作空間執行。使用實際的世界與實例識別碼，兩次擷取須指向同一個已提交 tick。

```powershell
$views = '[{"world_id":"coast","instance_id":"run-a","tick":0,"camera_id":"main"}]'
./b3d.cmd game render stream --views $views --width 64 --height 36 --seed 7 --json
./b3d.cmd game render reference --views $views --width 64 --height 36 --spp 8 --seed 7 --json
```

每個 `items[].frames[]` 的 `artifact` 指向不可變 JSON。使用 `game render compare --candidate-artifact <stream 檔> --reference-artifact <reference 檔>` 取得誤差圖、最差像素與來源圖元。影像是由左上往右下排列的線性 RGB 浮點陣列。原始幾何與識別平面均保存，`planes` 不會刪減診斷平面。可選的 `mask` 是等長布林陣列。兩圖的來源摘要、相機、世界、實例、時間、尺寸、遮罩、光源與色彩標度須相符。M11 候選可直接給該視圖的 `manifest_path`，優先讀 `scene_linear_f32`，其次按倍率還原半精度資料，驗證檔案摘要。M11 的材質尚未共用內容摘要，這類比較只提供診斷。

## 原生場景與重播

用 `scene` 取代 `views` 可重播獨立光學測例。範例見 [亮度基準腳本](../../scripts/m16_reference.py)。每個三角形指定 `a,b,c` 公尺座標、`entity_id`、`primitive_id` 與 `material`，可附 `geometry_instance_id,interface_id,uv`。材質接受 `base_color,emission,metallic,roughness,texture,opacity,cutoff,double_sided,transmission,ior,sigma_a`。光源放在 `scene.lights` 或共用 `lighting.lights`。M7 場景若未指定燈光，預設沿原預覽燈方向採 100 lx 平行光，可由 `materials` 按實體或 draw_key 套用材質覆寫。啟用分區模組後，指定 `views[].world_revision` 可查驗該版缺區與各分區內容是否可讀。此處的幾何仍取自 M7 場景。

`camera_path` 依序套用相機位置、目標、上方向和投影。單幀可指定 `cut`、`dev_generation`、`page_generation`、`budgets`、`lights`、`temporal`，自給場景還能整份替換 `scene`。每個視圖各有獨立歷史，裝置世代改變會清空頁表與探針。每幀記錄含編碼與寫檔的 `elapsed_ms`，不代表 GPU 幀間隔。配額與時域設定分見 [分頁](M16_PAGES.md)、[時域](M16_TEMPORAL.md)，射線與介質見 [光學](M16_TRACE.md)。

同時啟用 assets、play、animation 後，可用 `manifest_digest` 及視圖中的 `play_instance`、`pose_bindings` 把資產節點 ID 對應到角色 ID。來源網格與骨架頂點順序必須一致。宿主核對世界、tick 與兩幀頂點數後，從該角色當幀局部頂點產生獨立網格，保留前後姿態摘要。此路線只處理局部形變，節點位置沿用資產矩陣。跨模組動態姿勢的端到端結果仍待驗證。

## 參考判定

低樣本只供檢視。設 `convergence=true`、`spp>=1024`、`max_depth<=64` 並使用隨機像素內取樣，可用八組獨立種子分別量測起始樣本、兩倍樣本、兩倍樣本且兩倍深度。最終影像採第三組設定的八次平均。各批原始平面和樣本變異數以快照、完整場景、積分器版本、種子、採樣數及深度定位，寫入 `advanced/samples`。同設定重送可跳過完成的批次，取消在幀或批次邊界檢查。加倍樣本時會重算該批起始部分，各批結果不相加。

使用最後一組區域平均亮度的雙側 Student t 95% 信賴區間半寬、樣本加倍差與深度加倍差。三者均低於 `error_budget` 的十分之一，且各批均解出，才標示收斂。這只涵蓋指定區域平均，罕見焦散及亮點仍需獨立檢查。候選若有錯配、參考未收斂或介質未解，結果為 `indeterminate`。若資料一致且參考亮度總和大於零，可用 `relative_limit` 要求相對亮度誤差的通過判定。差異圖為逐通道絕對值。

## 交付範圍

此實作使用軟體 BVH、CPU 圖集與 CPU 探針。裝置配額降至最後一級時，若啟用 lighting 且已提交的原始相機、材質、幾何均可直接重用，會委派 M11 擷取線性色彩。自給場景或缺少相應模組則只保留直接照明，實際路線見 `paging.actual_profile`。硬體光追目前限選配射線查詢。硬體串流渲染、GPU 稀疏資源、跨分區視覺串流、骨架變形對應、G2 1080p 三輪效能尚未驗收。時間、記憶體估計與個別分析測例不得作為 M16-A06 通過依據。

## 本機實測紀錄

Windows x64、MSVC 19.44、Release、`advanced` 獨立原生建置。五個操作的 CLI 範例均通過解析與協議比對，未知頂層欄位在提交前即遭拒絕。以下為原生宿主結果，不含 Blender 執行測試。各腳本可重建原始資料，`.runtime` 下的個別目錄不隨原始碼發行。

| 驗收範圍 | 本輪結果 |
|---|---|
| M16-A01 | CPU 幾何工作集達配額 2.19 倍、貼圖達 6.64 倍。9 叢集由 610 個三角形簡化至 262 個，記錄的裂洞、重覆覆蓋、錯世代與近景通道差均為 0。 |
| M16-A02 | [選配 DXR 1.1 與雙精度對照](M16_DXR.md)通過原 56 條及新增 14 條案例。62 條實際 GPU 遍歷，8 條空場景語意檢查。96 個硬體候選的距離區間皆含解析值，另有 34 個共邊鄰接補查。 |
| M16-A03 | 介面、平板解析值及三項積分器交叉檢查通過。 |
| M16-A04 | [Harborlight 兩平台原封編輯器](M16_PROBES.md)均命中畫外鏡面標記，360 幀雙室的兩段關門 p95/B 為 0。固定開歷史、固定關歷史與跟隨網格開歷史的開門末 30 幀最差誤差分別為 9.83%、10.64%、9.48%。[原版及早期未過案例](M16_TEMPORAL.md)另列。 |
| M16-A05 | 並行 32×24 原生與 16×12 輸入重建，移走兩幀後殘差 p95 皆為 0，跳切與頁面及裝置世代切換均清除舊歷史。 |
| M16-A06 | 強制降級、嚴格拒絕及 600 幀恢復通過。兩個靜止世界的 M11 降級前後狀態與事件相同。G2 效能與完整移動路線的 M11 事件對照待驗。 |

`scripts/m16_reference.py` 在 `.runtime/m16/reference-haviy745/report.json` 留下 16 次原生操作。2×2 定亮牆的 100 lx 平行光與反照率 0.5 得到 50/π，信賴區間半寬、樣本差、深度差與候選相對誤差皆為 0，重送重用 24 個批次。移動相機及未收斂負例均未輸出通過判定。雙世界主相機 8×6 各擷取串流、參考及 1 B 幾何配額降級後，tick、狀態與事件保持相同。

另將本輪 M16 與 M11 原生靜態庫連結為獨立驗證版，`.runtime/m16/reference-ymxfzw5_/report.json` 記錄兩個世界均實際產生 M11 線性影像及差異診斷。這輪未使用全模組發行包。五個 CLI 操作用獨立建置及繁中工作空間、分支同步執行成功。
