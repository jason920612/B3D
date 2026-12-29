# M12 分區生成與人工編輯

由 `game.world.plan` 讀取 `island.relight`，以 `game.world.build` 發布，再以 `game.world.inspect` 查看分區內容。下列 JSON 只列 `parameters`，世界由協議目標選定。請先在測試分支建立初版。

```json
{
  "graph_ref": "island.relight",
  "cells": ["0,0", "1,0", "2,0"],
  "parameters": {"seed": 42, "population": 1000, "road_width": 6}
}
```

在 256 m 分格下，海岸公路沿 +X 通過 y=32 m，跨越兩條分區邊界。道路清單的 `segments` 保留 60 段 10 m 路段的來源鍵，跨格段以 `owns_start` 區分起點歸屬。橋面通過 x=400 m 的河道。藍牆位於 x=300 m，燈塔位於 x=600 m。燈塔的 `source_name` 對應原始 `Beacon_Lamp`，實際 Blender 物件 ID 需由 M8 來源映射查找。內建資產鎖固定程序化配方的版本摘要，可由 `asset_lock` 的 `city`、`road`、`lighthouse` 指定小寫 SHA256 修訂。清單中的碰撞殼為基本盒體，未包含原件網格、塔內階梯及室內玩法。

## 可重建範圍

| 變更 | 可觀察結果 |
|---|---|
| `population` 1,000 → 1,200 | `city/west/homes/lot-01` 保持藍牆，原西區 10 棟仍在，東區新增兩棟。各棟附居民數和街道連接。共同試玩配置將兩區組裝至格 `1,0`。 |
| 傳入 `legacy` 為 [城市檔](../../examples/city/world.json) | 依原格寬及 XY 順序分配人口，西、東區分屬 `0,0` 和 `1,0`，永久鍵保留街區名稱。 |
| `population` 改成 0 | 保留人工提案，報告失去目標的藍牆。確認撤回時才把對應覆寫設為 `null`。 |
| `road_width` 設為 24 | 回報 `ROAD_OVERLAP`、涉及房屋、相交區和可選調整，拒絕發布。 |
| `parameters.graph.terrain.op` 改為 `island.lowlands@1.0.0` | 降低地表起伏。只允許已實作的版本和接線，未知節點拒絕規劃。 |

### 移動已生成樹木

先用 `inspect` 取得樹的永久鍵。以下範例假設世界 ID 為 `island.relight`。局部位置以目的格原點為準，跨格移動保留來源鍵，舊格撤銷歸屬。刪除可用 `{"delete":true,"actor":"artist"}`，新增物件使用 `@new` 搭配 `owner_cell`、`actor` 和含 `kind`、`local`、`half_extent` 的 `add`。

```json
{
  "cells": ["0,0", "1,0"],
  "overrides": {
    "island.relight/0,0/vegetation/pine-0": {
      "actor": "artist",
      "field": "local",
      "owner_cell": "1,0",
      "value": [80, 120, 3]
    }
  }
}
```

覆寫可填 `base` 以檢查三方差異。若原生成值已變且不同於人工值，回報 `OVERRIDE_CONFLICT`。可修改 `local`、`facade`、`lamp`，或以 `asset` 固定含 `asset_id` 及 `revision` 的資產。每個永久鍵只支援一筆覆寫。編輯會在建立碰撞盒、統計居民及樹木之前套用。

## 清單與接縫

分區清單記錄半開範圍、層、來源與歸屬、跨格引用、邊界、連接埠、視覺分級、碰撞摘要、模擬統計、資源估值與依賴。實際串流資源仍需另行量測。生成圖固定算子版本、輸入埠、鄰域、用途和項目上限。高程共用格角樣本，採雙線性插值並套用海岸和河道剖面。植被從永久錨點與周圍一圈來源格取候選，以種子、來源鍵、用途分流亂數，距離小於 5 m 時依優先值與永久鍵裁決。只發布錨點落在當前分區的候選。

每條邊由兩端各自重建相同來源描述和摘要。驗證兩端高程剖面、河道、道路方向、寬度、來源修訂和實際連接埠。任一端摘要或內容不合即回報 `SEAM_MISMATCH`。此模型為有限相依的海岸地形與指定幹線。重分格後的永久鍵對照由[世界清單](M12_START.md)提供。尚未支援任意流域求解、通用道路改線或執行外部 M5 工具。

## 原生生成器檢查

Windows x64、MSVC 14.44、`/fp:strict`，以 [generate.cpp](../../game/world/generate.cpp) 的 SHA256 `cd101dd0ef99877997ec1b82e545586fcc64d2de3baeb7e88e2c9360f7f690d5` 直接連結既有 M6 核心，執行本機暫存測試 `.runtime/m12/gen/check.exe`，結束碼 0，輸出 `PASS`。

重現條件為預設來源、格寬各取 128、256、512 m，遍歷 x = −2 至 5、y = −1 至 1。每格分別和東、北鄰格呼叫 `validate_edges`，以 `terrain_height` 沿兩條邊逐公尺含端點比對，72 格的兩向邊值均完全相同。將 `2,0` 的西側道路連接埠寬度單獨改為 15 後，和 `1,0` 比較能發現不相容。另核對預設藍牆、1,200 人、24 m 道路衝突、跨格移樹只保留單一歸屬、原始城市格寬下兩區各 1,000 和 200 人。完整 CLI 分支測試見 [m12_world.py](../../scripts/m12_world.py)。上述原生檢查未啟動 Blender、遊戲視窗或全圖串流。
