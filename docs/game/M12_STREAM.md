# M12 分區串流與換格

原生 `game.world.stream` 以 `game.runtime.create` 建立的實例為目標。先用 `game.world.plan` 與 `game.world.build` 發布該世界。首次成功時固定來源版本，若有指定 `revision` 便開啟該版。串流有獨立的提交游標，從 tick 1 開始，每次遞增 1。實例使用 M6 步長，不會連帶推進 M6 的計數器示例。批次由各實例分別提交。

## 叫用方式

在已發布 `0,0` 和 `1,0` 的世界，送出下列 `parameters`。格鍵使用 `x,y`，座標也接受三個數值組成的公尺陣列。

```json
{
  "tick": 1,
  "sources": [
    {
      "source_id": "car",
      "action": "add",
      "position": {"cell": ["0", "0", "0"], "local": [255.75, 32, 2]},
      "velocity_mps": [30, 0, 0],
      "layers": ["collision", "visual"],
      "priority": 20,
      "deadline_tick": 1
    },
    {"source_id": "nav", "cells": ["0,0", "1,0"], "layers": ["navigation"]}
  ],
  "budget": {"ram_bytes": 16777216, "concurrent": 2, "min_resident_ticks": 2},
  "query": {"origin": [255.75, 32, 2], "direction": [1, 0, 0], "max_m": 10}
}
```

- `action` 可為 `add`、`update`、`teleport`、`release`，省略採 `update`。更新只改該來源，`release_tick` 可指定解除時間。瞬移先準備新位置必要區域，未齊全時繼續保有舊位置。不同來源的同一格共用讀取。`requests`、`reference_counts` 和 `ready` 分別記錄逐格來源、引用數與就緒層。
- `radius`、`prefetch` 以格為單位，均為 XY 方形半徑。預測使用最近 256 次成功載入耗時的 p95，乘以速度，再加煞車距離和一步平移。`brake_mps2` 預設為 6，`sweep_radius_m` 另將步進範圍向外擴張。`prefetch_only:true` 可指明推測請求。選用未發布的預取位置會在世界邊界截止，必要位置未發布則回 `UNPUBLISHED`。
- `budget` 可提供 `ram_bytes`、`vram_bytes`、`cpu_us`、`io_bytes` 和 `concurrent`。巢狀 `host` 可指定同名主機上限。載入前以磁碟長度估計 JSON 記憶體與 CPU 費用，`estimated` 不代表作業系統或顯示驅動實測。超額優先放棄預取及視覺細節，`fallback_lod` 回報待降級的格。必要費用超額時回 `deficit`，不降低碰撞精度。讀檔與摘要驗證以限量非同步工作執行，預設等待整批完成。
- 可在 `budget` 指定 `read_timeout_ms`。0 表示等待，1 至 60,000 表示此步整批讀取共享的毫秒期限。沿用上一份已提交的預算，送新預算時可改為 0。逾時格的 `failures` 原因為 `READ_TIMEOUT`，不再接受該次讀取結果。必要格逾時保留上一步，可在下一次呼叫改換目的地或原步重試。未完成工作仍占記憶體與併發額度，重新進入原宿主時會清理，`discarded_reads` 回報格、舊世代與實際讀取結果。這是行程內的診斷，最多保留 128 筆，並非持久事件。宿主同時最多保留 32 份受限工作。檔案系統阻塞無法強制中止，程序結束時仍等待已啟動的工作，期限只限制讀取結果採用和本步提交，不保證整個命令的牆鐘時間。詳見[遲到讀取](M12_LATE.md)。
- `references` 為格鍵到未釋放使用者的映射，例如 `{"0,0":["gpu:12","contact:a"]}`。明示 `{}` 清除引用。失去所有來源、最短駐留期已過、未被其他使用者持有的格才能卸載。提交以單一實例狀態檔原子替換，保留 `dynamic`、剛體、接觸及游標。未成功保存時不替換主機記憶體的駐留清單。`dynamic.fractures` 中的 `old_bounds`、`new_bounds` 取 `min` 和 `max` 三軸公尺值，回傳相交的已發布格 `dirty`。
- `committed:false` 時 `tick` 仍為上次提交值，`retry_tick` 指出可重試步，`failures` 和 `missing` 分開標出全部缺件和必要缺件。修復後用相同輸入再送一次。若同一實例在其他呼叫中已往前，逾期 tick 回 `REVISION_CONFLICT`。單一實例從讀取至發布皆持有檔案鎖。
- `query` 對已駐留的靜態分區碰撞盒取最近射線交點，等距依 `entity_id` 排序。可能改變最近命中的未知格使結果為 `status:"incomplete"`、`hit:null`，並列出 `missing`。此處不查動態剛體，完整 M9 幾何查詢另見 `game.physics.query`。

## 剛體與重播

啟用 `physics` 模組時，`bodies` 接受 M9 單一形狀剛體陣列，位置欄位改用 `position`。支援球、直立膠囊、長方體，步長為 1/60 秒，預設零重力。每個實體只允許一個寫入者。各體先以可包住旋轉的半徑及平移範圍求必要格，全部驗證後才將座標轉至第一體附近執行 M9 步進。結果 `bodies` 含格座標、局部公尺、速度、睡眠及 `owner_cell`，`contacts`、`events` 的見證點相對於 `physics_origin`。未傳 `bodies` 會延續上步的剛體，傳空陣列則清除。關節輸入放入 `dynamic.joints`。

一次提交回 `log_id`。用 `game.world.inspect` 搭配 `{"residency":true,"log_id":"…"}` 讀回 `records`，按順序傳給相同來源新實例的 `replay`。回放重用原先的預測時間和輸入，核對啟用、卸載、接觸事件及 tick。資料損壞或載入失敗仍需修復才能重試。

## 重跑與判讀

```powershell
.\scripts\build_game.ps1 -Modules world,physics -Headless -BuildDir .runtime/m12/stream -Target b3d-game
python scripts/m12_stream.py --rounds 3
```

腳本每次在 `.runtime/m12/trials` 另建目錄，保留原生請求與回應、平台、執行檔摘要、逐步記錄、報告和測試世界。破壞及還原僅針對本輪建立的分區。省略 `--rounds` 可單獨驗證 A02 與 A03。使用未啟用 M9 的版本時可加 `--no-physics`，此時略過 A02。

| 案例 | 腳本核對項目 |
|---|---|
| M12-A02 | 原點及正負十億公尺的雙原點相對軌跡、負座標、直角轉彎、兩側道路邊界及跨格球體碰撞，核對唯一開始事件與遷移位置。 |
| M12-A03 | 兩個實例中分別移走必要檔和破壞預取檔，讀回停步及缺格查詢，確認另一實例可提交。還原檔案後取消、重試、瞬移、重播及縮減預算。 |
| M12-A05 | 64 × 64 格，兩個相距 150 m 的串流來源以 30 m/s 沿海岸平移，半徑 2 格、預取 4 格。每輪 1,800 步暖機後記錄 7,200 步。每輪使用獨立實例，批次以同一主機程序的固定步長執行。`step_ms` 含位置需求、載入、驗證及記憶體狀態切換，`commit_ms` 僅計最後的記憶體狀態切換。批次的落盤在最後一步後執行。 |

此診斷未建立兩個實際圖形視圖，也未量取 GPU 顯存、作業系統駐留峰值或實時呈現間隔。A05 正式 G1 驗收仍需依[量測規格](VALIDATION.md)在指定設備另測。

## 本機驗證紀錄

以 Windows x64、Release、`world,physics` 無視窗組態執行上方三輪命令。證據保存在本機 `.runtime/m12/trials/stream-1798530950010011500`，可比對該目錄 `manifest.json` 的執行檔 SHA-256 與 `requests.jsonl`、`samples.jsonl`、`report.json`。前一次單輪診斷另存 `stream-1798530810462128600`。首次在連結器仍持有執行檔時啟動，未能讀取摘要，該次沒有驗收樣本。

- **M12-A02 通過本案例。** 三處的最大相對位置誤差及兩側道路端點誤差皆為 0 m。球體於 0.0125 s 接觸，下一步為持續接觸，未重發開始事件。
- **M12-A03 通過本案例。** 必要格失聯時仍為 tick 1，另一實例抵達 tick 2。修復後第 3 次提交嘗試成功，重播的實體狀態與事件完全一致。將 RAM 預算縮至 1 byte 時回報缺少 43,079 bytes，提交游標未前移。解除最後的 GPU 引用後可卸載。
- **M12-A05 受阻。** 三輪各自完整提交 9,000 步，兩個來源都推進 4,499.5 m，估計 RAM 峰值均為 2,347,560 bytes。以下為三輪各自暖機後 7,200 筆樣本，單位為 ms。成功提交允許同步等待分區讀取，不能據此推論實機遊玩時沒有等待。

| 輪次 | 記憶體提交 p50 | p95 | p99 | 最大 | 超出 2 ms 次數 | 最長連續超出步數 | 全步 p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.2601 | 0.7520 | 4.8029 | 124.4468 | 148 | 3 | 5.9126 |
| 2 | 0.2583 | 0.6507 | 2.6706 | 61.5685 | 104 | 2 | 3.4734 |
| 3 | 0.2572 | 0.7806 | 3.0603 | 31.0621 | 127 | 3 | 3.8597 |
