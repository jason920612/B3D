# M12 開放世界原生模組

需要同時觀察遠距地區時，請參考[雙視圖換格](M12_REBASE.md)。開發版可由 CLI 為每個視圖分別指定渲染原點，保持其他視圖的歷史與世界狀態。

本頁說明可從原始碼建置的範圍。完整門檻見 [M12 規格](M12.md)，分區內容見[生成與人工編輯](M12_GENERATE.md)。建置用獨立目錄，避免覆蓋使用中的執行檔或原始專案。

## 先建置再檢查兩格

在專案根目錄用 PowerShell 執行。只想驗證原生模組時，可直接使用下列獨立建置和腳本。腳本會新增唯一的測試資料夾，保留逐次請求、回應、退出碼和耗時。

```powershell
./scripts/build_game.ps1 -Modules world -Headless -Jobs 2 -BuildDir .runtime/m12/check -Target b3d-game
python -m unittest tests.test_m12_cli
python scripts/m12_world.py --exe .runtime/m12/check/b3d-game.exe --full
```

整合 CLI 需要預設建置包含 `world` 且工作空間已初始化。下例使用一個新的空白專案，先計畫再提交，最後只讀城市格。若本機已有同名工作空間，請另選路徑。

```powershell
$ws = '.\island-demo'
.\b3d.cmd workspace init coast --path $ws --json
$common = @('--workspace',$ws,'--branch','main','--target','island.relight','--json')
$plan = .\b3d.cmd game world plan --graph-ref island.relight @common | ConvertFrom-Json
if ($plan.success -and !$plan.result.conflicts.Count) {
    .\b3d.cmd game world build --plan-id $plan.result.plan_id @common
}
.\b3d.cmd game world inspect --cells '["1,0"]' @common
```

### 選取區域、版本與來源

- `cells` 為不重複的 `"x,y"` 字串陣列。可改用閉區間 `region: [-32,-32,31,31]` 選取 4,096 格。單次最多 65,536 格。新世界未選區時建立港口、城市、塔三格。明列 `publish_cells` 限定可發布區域，僅建置一部分時從 `missing_cells` 追蹤缺口。未發布處不得當成空格。
- `game.world.plan` 先產生不可變分區和計畫，回傳 `plan_id`、讀寫集、快取命中、接縫邊數及衝突。已發布格會核對相依輸入並更新受影響的部分。切換相機不重建地形。生成時各層一起建置，`layers` 可檢查所需層或篩選查詢。計畫不移動分支頭。
- `game.world.build` 只接受原目標集合及順序。提交前重新讀取分區且驗內容摘要，鎖定同一世界並重驗分支版本。若來源已改回報 `PLAN_EXPIRED`。有覆寫或接縫衝突時回報 `REVISION_CONFLICT`。多個世界逐一提交，部分失敗從 `error.details.items` 查詢。
- `game.world.inspect` 可用 `revision` 讀舊版。用 `summary: true` 只取格鍵及摘要。按字串排序，以 `page_size` 和回覆的 `next` 作下次的 `after`。跨頁時固定同一版。查實例則使用 `residency: true`，目標改填實例 ID。
- `positions` 支援三軸公尺陣列和 `{"cell":["-1","0","0"],"local":[255.75,32,0]}`。格索引用十進位有號 64 位字串，局部值超出格寬時向下進位。可傳 `origin` 計算相對座標。絕對公尺或相對差達 2⁴² m 時拒絕，遠距可改用接近的格原點。生成器另為鄰域運算限制每軸索引絕對值小於 2⁴⁴。
- 切換 `parameters.cell_size` 時同時指定新範圍的 `publish_cells`。在新版本查詢 `migration`，`mapped` 為永久鍵在新舊格的對應，`added` 為新增鍵，`unresolved` 為無法直接對應的舊鍵。系統不猜測拆分與合併的繼承關係。
- 搭配 M10 及世界模組建置時，遊玩指定 `stream_instance_id` 會按實例逐步跟隨位置。遊玩天候預設從中午開始，時間倍率 240。若要用環境取樣核對同一時刻，指定相同種子並在首次取樣給 `environment: {"start_hour":12,"time_scale":240}`。固定天氣仍優先。詳見[環境設定](M12_ENV.md)。

### 分支、提案與回復

1. 保留主線建置回傳的 `revision`。新分支的 `game.world.plan` 填 `fork_revision` 為該版，並設定覆寫或參數，接著在新分支建置。兩端共用不可變產物。
2. 以主線為目標，執行 `game.world.merge`，傳入 `source_branch`、`ancestor_revision`、`mode: "plan"`。系統核對共同祖先，遞迴比較來源欄位，有歧義時保留三方值，再檢查跨格歸屬、房屋和道路範圍。衝突時可在原分支另提修正，不會移動任一分支頭。
3. 通過時改成 `mode: "commit"` 並附 `plan_id`。目標或來源有新提交即拒絕舊計畫。舊清單可用 `revision` 查閱或在另一空分支以 `fork_revision` 回復。原生直連要遵循 CLI 的分支目錄命名方式，將 UTF-8 分支名 SHA256 作為同工作空間下的目錄名。

### 驗收邊界

目前是有界的程序化地表和基本碰撞幾何。舊城市以 `legacy` 接受 JSON 內容，保留來源格鍵、時間軸及既有覆寫。外部 M5 算子、M8 任意網格與衝突提案互通、一般化流域失效、Z 分層、無界生成及自動拆併譜系尚未完成。建置並行數控制的是原生工作執行緒。A01 原腳本使用一與八個工作執行緒。另以[跨程序重建](M12_PROCESSES.md)核對單宿主及八個獨立宿主，分片由驗收腳本協調。

| 項目 | 驗證入口 | 判定依據 |
|---|---|---|
| CLI | `python -m unittest tests.test_m12_cli` | 六個範例的旗標及 JSON 等價，無效輸入於送往原生前拒絕 |
| A01 | `scripts/m12_world.py --full` | 兩格接縫、全圖摘要、跨格移樹、三方合併與過期、固定屋衝突、人口與孤立覆寫、舊城市及負座標 |
| A02、A03、A05 | `scripts/m12_stream.py` | 實例串流與幾何測試。資源估值不可代替真實 GPU 峰值或雙視圖量測 |
| A04 | `scripts/m12_environment.py --full` | 日夜、降雨、水量及整數帳本。時間序列與實際遊戲畫面分開判定 |

以上腳本單獨執行無法證明完整的燈塔試玩、修理存檔、圖形呈現及 G1 硬體門檻。

## 原生執行紀錄

Windows x64，MSVC 19.44，Release，`world` 獨立建置的執行檔 SHA256 為 `23e2a4ee0d0777d0331ef315ba9fedae436a3753ea0be6152de6f5b9b05f29b5`。本次三個 CLI 測試通過，含兩個世界在同一個有中文路徑和分支名的工作空間實際規劃、拒絕子集合提交、建置和檢視。

本機原始紀錄在 `.runtime/m12/world-x1vxmztn/requests.jsonl`，摘要在同目錄 `report.json`。重跑用上方 `--full` 指令，不需要原先的快取。

| 檢查 | 結果 |
|---|---|
| 兩格起步、全圖逆序 | 開始兩格共用一條接縫。全圖 x、y 各 −32 至 31，共 4,096 格、8,064 條接縫。1 及 8 個工作執行緒的內容摘要同為 `e868217350c6f036d3122ff0d6ae3d10ad8b8f834f1430fe809a3602bfdb4437` |
| 永久鍵與歸屬 | 兩次均為 `eac0c766ec00bcd9dd0cef4a7d52ce4200d727e63adce8c5e048f830d9344bc9`。另測分格從 256 改為 512 m，藍牆從格 `1,0` 映射至 `0,0` |
| 道路與移樹 | 6 m 改 8 m 和人工移樹由兩分支合併後，內容摘要與完整重建同為 `df291ca632b3bdb4eca935f2984ddd1971aa05093c5831e2f4a5c4466ad2558d` |
| 攔截衝突 | 路寬 24 m 與固定屋相撞，拒絕發布並核對兩個分支頭未變。來源分支更新會使舊合併計畫過期。兩端同改路寬保留 6、8、9 三方值 |
| 城市與舊版 | 人口改為 1,200 僅重建 `1,0`，12 棟和藍牆、移樹皆核對。人口 0 產生孤立提案且未覆蓋有效版本。另實測舊城市兩格格寬 1,000 m |

跨格碰撞、串流失敗與資源診斷另見[串流實測](M12_STREAM.md)，環境與守恆檢查另見[環境實測](M12_ENV.md)。

## 跨模組試玩與存檔

使用完整整合建置執行 `python scripts/m12_play.py`。腳本在獨立目錄複製原生宿主和相依 DLL，以 `game.runtime.create` 建立串流實例，再用 `game.play.start`、`game.play.run` 驅動無視窗角色往返燈塔。這次設定為中午開始、時間倍率 300，測試區域為 15 格，涵蓋港口西側及兩個道路邊界。另以 −10⁻¹⁶ m 檢查落地時極小負座標仍在格 −1，局部值嚴格小於 256。

實測整合執行檔 SHA256 為 `ebdf20b4cb909751ee5cbc0f0dc2e0a71ddcb2db5cdae0114b3552fbd3c801a0`。本機報告為 `.runtime/m12/play-3iu5rhjh/report.json`，同目錄保存 `requests.jsonl`、遊玩軌跡、逐步串流日誌和存檔。核對全部 5,233 步的啟用與卸載記錄，四次駕車穿越時目的格皆已啟用。

| tick | 邊界 m | 目的格 | 車速 m/s |
|---|---:|---|---:|
| 1,141 | 256 | `1,0` | 17.96 |
| 1,996 | 512 | `2,0` | 17.96 |
| 3,343 | 512 | `1,0` | −18.00 |
| 4,196 | 256 | `0,0` | −18.00 |

途中經歷晴、雨、黃昏及夜間。回港後以同 tick 和位置比對 `game.world.sample` 與玩家觀測的氣候，結果相同。修理完成存檔後把人口改為 1,200，重建後查得 12 棟建築和原藍牆。載入存檔後塔燈仍亮、保險絲已消耗、獎勵為 1。原串流實例仍固定舊版。人口為 0 的提案顯示孤立覆寫，已發布版本未變。

這項整合檢查使用玩法的島嶼場景和分區就緒條件，未驗證重建後的 12 棟都實際繪製於遊戲視窗。測試進行中應經由查詢操作讀取狀態，直接用不允許共用刪除的工具打開 `state.json` 可能阻止 Windows 原子替換。
