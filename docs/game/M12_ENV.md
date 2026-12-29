# M12 持續環境與 24 小時重播

## 驗證卸載後的宿主交接

使用 Windows 原生宿主及同版 `b3d_counter_v1.dll`。宿主需有 world、render 和 lighting 模組才能一併擷取畫面。驗收腳本在檢查程序身分時使用 Python 的 psutil，這個依賴只用於 `--verify-host`。

```powershell
python -B -X utf8 scripts/m12_environment.py --exe .runtime/game/build/b3d-game.exe --full --capture --verify-host --out .runtime/m12/host-check
```

以 Headland 的 Windows 建置在獨立工作目錄[實測 24 小時](M12_ENV_RESTART.json)。第一次只帶執行檔，缺少計數器模組，在建立實例時收到 `CAPABILITY_UNAVAILABLE`。加入同版模組後先完成九格檢查，再建置 64 × 64 格，以其中九格做流域取樣。這項測試沒有同時模擬 4,096 格。

完整一輪在正午前釋放 `0,0`。串流 tick 2 的活躍集合為空。依執行檔、`--host` 模式及工作目錄找到唯一宿主 PID 86740，實際等待其正常閒置退出約 5.219 秒。新請求由 PID 86100 接手，讀回完整串流狀態逐欄相同。下一小時由同一新宿主在串流 tick 3 重載。這些 PID 為本輪量測值，各輪獨立核對。原生 CLI 只負責轉送命令，不能用其 PID 代替宿主識別。

分段續跑與整日對照在環境 tick 86,400 的樣本、帳本、事件游標、分鐘及版本相同。最大水量帳差約 1.237 × 10⁻¹⁰ m³，乾盆、交通與生態整數帳差為零，砍伐事件一次。完整報告另含逐時樣本及午夜、正午、午後雨景的輸出摘要。原始 `protocol.jsonl` 共 44 組請求與回覆，SHA-256 為 `3234e2528a974aed7834f0dc15cd8dc228c6a6377237e79571e2f7bf1f68cb06`。僅驗正常退出，未模擬程序崩潰或斷電。

## 對已建置世界取樣

先以 `game.world.plan`、`game.world.build` 建置目標區域。再用 `game.runtime.create` 的 `targets` 指定該世界，以 `{"fixture":"counter"}` 取得隔離的實例 ID。以下為 `game.world.sample` 的原生協議範例，將 `run-…` 換成該實例。每個目標獨立保存時間、設定和事件。

```json
{
  "protocol": "1.0",
  "request_id": "coast-01",
  "operation": "game.world.sample",
  "targets": ["run-…"],
  "parameters": {
    "tick": 3600,
    "positions": [[128,128,1],[400,128,0],[128,-50,0]],
    "environment": {
      "start_date":"2026-06-21", "latitude":24, "tick_hz":60, "time_scale":60,
      "basin_cells":["0,-1","0,0","1,0","1,1"], "traffic_demand":6, "water_m3":8000
    },
    "fields":["terrain","water","climate","traffic","ecology"],
    "near_cells":["0,0"],
    "events":[{"event_id":"barrier","tick":600,"action":"close","cell_id":"1,0"}]
  }
}
```

取 `samples[0].climate` 放入 M11 的 `parameters.environment`。向量由地表指向太陽，+X 東、+Y 北、+Z 上，光照單位 lux。遊戲端可用 `world/environment.hpp` 中的 `weather` 對 256 m 正規化位置、同一設定、種子與 tick 即時計算相同結果。日相採本地時間，氣候依年相、緯度、空間連續的週期波和種子變化，供遊戲使用。

## 時間、載入與差異

* `environment.v1` 預設從本地午夜開始。`start_hour` 可指定 0 至 23 的起始整點，調整日相和潮汐，模擬步數仍由零開始。預設每實際秒 60 tick，每實際秒 60 遊戲秒。時間由整數 tick 和設定求得，查詢同一 tick 不會流逝。天氣和潮汐逐點取樣，交通、水量每遊戲分鐘更新，族群每遊戲小時計算。模型可提前試算，不推進 M6 的實例 tick。
* 首次取樣固定 `revision` 和 `environment`。未傳 `basin_cells` 則以該版已建置格為封閉邊界，最多 4096 格。缺少指定的必要格回 `WAIT_TIMEOUT`，觀測點超出範圍則該點回 `incomplete` 與 `missing_cells`。每次上限 5000 萬格分鐘，可分段續跑。
* `near_cells` 預設為取樣點所在格。近區展開目前車輛、路段進度、前車的下一格預約及最多八隻野生動物。遠區維護到達時間佇列和族群總數，重新展開時減去已顯示數量。兩者共享固定步帳本。這個選項不修改串流引用，也不改變實體移交順序。
* 在新 tick 送入 `events`，每筆需有唯一的 `event_id`、生效 `tick`、`cell_id`、`action`。道路用 `close`、`open`，砍伐用 `harvest` 並附 `samples[i].ecology.trees` 中的 `entity_id`。同 tick 依事件鍵排序，原樣重送只生效一次，修改既有鍵回 `IDEMPOTENCY_CONFLICT`。新事件須晚於上次提交。失敗不發布。
* 每個實例有個別寫入鎖和原子檢查點。回查較早時間從初始狀態與事件重算，保留最新檢查點。這份檢查點獨立於 M6 快照。砍伐狀態由環境取樣回傳，原始分區網格和物理代理保留。

## 模型和限制

海面採 0.7 m 振幅、12.42 小時週期，獨立於內陸水帳。河湖用每格單一儲量、地形床高與有效面積計算水頭。東、北共享邊各只記一次流量，出流受該步可用量限制，兩端異號入帳。輸出水深、流速、岸線與浸沒狀態。封閉流域邊界交換為零，`weather:"dry"` 可關閉降雨。`water_m3` 是每格初始淡水量。未模擬細浪或浮力。

交通模型沿海岸道路向東行駛，每段最多八車，通行時間兩分鐘，每三分鐘紅燈一分鐘，每個路口每分鐘最多放行一車。封路期間車輛等待。`traffic_demand` 是每個路段每小時嘗試出發數。族群容量受高程、人類用地、樹木、水量和雨量調節。砍伐按生成時的永久鍵記錄，野生動物以匿名數量為準。

## M12-A04 重現

```powershell
.\scripts\build_game.ps1 -Modules world -Headless -BuildDir .runtime/m12/env -Target b3d-game
python scripts/m12_environment.py
python scripts/m12_environment.py --full
```

預設建置海岸、河流、森林與海洋共九格。`--full` 建置 64 × 64 的共同專案，再以相同九格作封閉流域。可加 `--exe` 指向其他含 world 的原生執行檔，`--out` 指定未建立的新目錄。每次在獨立工作區執行。

腳本在第 12 小時釋放串流來源並等待原生服務超過閒置期限，取遠區樣本，第 13 小時再載入。另用一個實例一次前進整日，比對逐點結果、事件游標與帳本，第三個實例驗證乾涸零輸入。核對 `peak_error_m3`、`traffic_error`、`ecology_error`、封路、砍伐及回查。保存原始 `protocol.jsonl`、逐時 `report.json` 和日照與雨量圖 `climate.svg`。

使用同時啟用 M7、M11 與 world 的執行檔可加 `--capture`，以同一個 M6 快照及相機分別送出午夜、正午和日間最大降雨時的光照輸入，保留 M11 的 PNG。也可傳入 `--lighting-exe .runtime/m11/check/b3d-game.exe` 另開隔離工作區，將相同環境輸入送至獨立的 M11 建置。對照畫面採用 M12 的太陽方向及照度，依雲量換算天光顏色與亮度，日間固定同一曝光，夜間另選曝光。畫面比較日夜照明，雨量由數值核對，未繪製雨滴。

## 2026-12-29 原生實測

在 Windows x64 10.0.26200 先跑九格，接著執行下列完整地圖測試。報告與封包保存在本機 `.runtime/m12/environment-20261229-155841-449640/`。原生世界執行檔 SHA-256 為 `23e2a4ee0d0777d0331ef315ba9fedae436a3753ea0be6152de6f5b9b05f29b5`，M11 為 `cf831426dde38c71b3d275574f125ddd1e0b92f244570151a30ebf01cb973d35`，世界修訂為 `ab48bdc5fad76b20db246694b49a19c48483d167b979d7e9724efc9ec4b3a571`。

```powershell
python scripts/m12_environment.py --exe .runtime/m12/check/b3d-game.exe --lighting-exe .runtime/m11/check/b3d-game.exe --full
```

| 核對項目 | 實測結果 |
|---|---|
| 分段續跑與一次模擬 | 86,400 tick、1,440 個環境步，終點樣本、帳本、事件游標與版本完全相同。回查起點和重送事件後，終點不變 |
| 水量 | 初始 48,000 m³，雨水 10,245.15036 m³，蒸發 507.60906 m³，剩餘 57,737.54130 m³。最大帳差 1.237 × 10⁻¹⁰ m³，乾盆全程 0 |
| 交通 | 426 車出發、423 次跨段、423 車離開、3 車留存，整數帳差 0 |
| 生態 | 初始 166、出生 48、死亡 12、遷入及遷出各 7、最後 202，整數帳差 0。砍伐一次，重新載入未復生 |
| M11 對照 | 燈塔樣景在 tick 0、43,200、54,000 產出不同的 512 × 288 PNG，逐一核對摘要和畫面。對應午夜、正午和午後降雨時的照明 |

本次檢查涵蓋原生 CLI 的串流釋放與重載、跨程序檢查點及獨立 M11 燈塔樣景。測試等待六秒讓服務依五秒閒置規則退出，未另外追蹤主機 PID。這次沒有量測 4096 格同時運行的成本，也沒有執行 Blender 或玩家視窗。
