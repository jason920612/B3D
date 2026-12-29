# M14-2　跨分區步行與封路

原生實作在 [nav.cpp](../../game/npc/nav.cpp)，可透過 `game.nav.build` 發布一整組分片，再以 `game.nav.path` 查詢。查詢不取得狹道通行權，也不改角色座標或歸屬。呼叫者若附 `world_id`，會更新 M12 的導航串流來源。

## 兩個實例共用一座橋

[測試](../../tests/test_m14_nav.py)中的 `coast()` 定義西岸、橋、海岸道路和東岸。以下是同一組原生請求的建置範例。工作區 CLI 的目標轉換沿用遊戲協議。

```json
{
  "protocol": "1.0",
  "request_id": "nav-build",
  "operation": "game.nav.build",
  "targets": ["island.relight"],
  "parameters": {
    "cell_ids": ["0,0", "1,0"],
    "profile_ref": "guard",
    "build_settings": {
      "cells": [
        {"cell_id": "0,0", "cell_revision": 1, "collision_digest": "bank", "surfaces": [
          {"id": "west", "min_m": [0,0,0], "max_m": [1,4,0]},
          {"id": "bridge", "min_m": [1,0,0], "max_m": [3,1,0]},
          {"id": "coast", "min_m": [1,3,0], "max_m": [3,4,0]}
        ]},
        {"cell_id": "1,0", "cell_revision": 1, "collision_digest": "east", "surfaces": [
          {"id": "east", "min_m": [3,0,0], "max_m": [4,4,0]}
        ]}
      ]
    }
  }
}
```

查詢時把 `result.items[0].profile_digest` 放入下方 `profile_digest`。移除 `blocked_ids`、`block_revision` 和 `ready_cells` 可查未封路的完整路線。只移除 `ready_cells` 可查繞道後的完整路線。

```json
{
  "protocol": "1.0",
  "request_id": "nav-query",
  "operation": "game.nav.path",
  "targets": ["alpha"],
  "parameters": {
    "source_id": "island.relight",
    "profile_digest": "<profile_digest>",
    "start": {"cell_id": "0,0", "position_m": [0.5,0.5,0]},
    "goal": {"cell_id": "1,0", "position_m": [3.5,0.5,0]},
    "tick": 1,
    "blocked_ids": ["bridge"],
    "block_revision": 1,
    "ready_cells": ["0,0"]
  }
}
```

## 建置規則

- `build_settings.cells` 是本次完整清單。每個碰撞面用共用公尺座標表達矩形上表面，XY 邊界對齊 `resolution_m`（預設 1），Z 在 X 方向線性插值。厚度 `thickness_m` 預設 0.1。可重疊不同高度的橋面，拒絕同高重疊。每欄最多 64 層，總數最多 250,000 個取樣面。尚未提供任意三角網格匯入。
- `profile` 可覆寫預設 `radius=0.35`、`height=1.8`、`max_slope=40` 度、`step_height=0.3`、`speed_mps=1.5`。半徑以網格中心的保守方形鄰域退縮，限制為最多八倍格距。起終點投影到同分區最近可行走面中心，距離高於 `projection_m`（預設一格）即拒絕。
- `overrides` 可按面 ID 設 `forbidden` 或非負 `cost_ms`。跨格入口由共享邊與可跨越階差推導，`cells[].portals` 可另要求雙邊 `to`、`boundary_digest` 相符且兩格確有通路。建置驗證通過才用原子寫入更新來源。現行實作完整取樣，`rebuilt_cells` 列出摘要變動的分片。
- `links` 用於需要另行互動的連結。每筆包含 `id`、`kind`（jump、ladder、ferry、door、bridge 或 lift）、`from`、`to`、`failure` 三個分區座標、布林 `bidirectional`、正整數 `capacity`、字串 `condition` 和可選的 `cost_ms`。非空條件必須列在查詢 `conditions`。路線只交付連結資料，動作和預約由玩法與群體仲裁決定。

## 查詢、失效與串流

先從終點反向搜尋可達分區，再用零啟發值的 A* 搜尋四鄰接走廊。成本以毫秒量化，平手依穩定 ID 排序。回傳 `corridor` 包含多邊形中心與連結，`corners` 只略過等向共線點。搜尋超過 `expansion_budget` 回 `pending`，呼叫者可增加配額重查。缺格時只走已確認的 `partial` 前綴，起點缺格則回 `pending`。完整可查範圍沒有通路時回 `unreachable`。

來源封鎖和查詢的臨時 `blocked_ids` 取聯集。傳入先前的 `ticket` 作為 `previous_ticket` 可取得 `rejected_previous`，列出目標、世代、導航清單、世界或封鎖層的版本差異。查詢依現有快照重算，不沿用舊走廊。未附 `world_id` 時，`ready_cells` 和每次封鎖層由呼叫者提供，未附 `ready_cells` 視為所有已發布格可查。

使用 M12 時，先 `game.world.plan/build` 與 `game.runtime.create`。將同一個 `world_revision` 傳入導航建置與查詢。查詢的目標改用實例 ID，帶上 `world_id`，以 `stream_source_id` 區分來源。首次路線會提出整段所需格的 `navigation` 層請求，再按 M12 已提交的 `ready` 重算。串流步由 `stream_tick` 指定，預設取查詢 tick，失敗須以相同串流步重試。可用 `stream_budget.concurrent=0` 暫緩新格。導航輸入幾何由呼叫者提供，世界版本與實例會核對，但 M12 串流測試沒有獨立驗證手工碰撞面和程序地形一致。

## 重現 A02

```powershell
.\scripts\build_game.ps1 -Modules world,physics,npc -BuildDir .runtime/m14/navcheck -Headless -Target b3d-game
$env:B3D_M14_EXE = Resolve-Path .runtime/m14/navcheck/b3d-game.exe
$env:B3D_M14_WORLD = '1'
$env:B3D_M14_REPORT = '.runtime/m14/navcheck/results'
python tests/test_m14_nav.py -v
```

測試以獨立暫存根目錄執行。未指定 `B3D_M14_WORLD` 只驗證手工快照。完整串流測試包括兩個實例的路線、分區就緒、重試與 M9 動態剛體的跨格移交。

### A02 局部整合實測

Windows x64、MSVC 19.44，使用原生 `.runtime/m14/nav/b3d-game.exe`，SHA-256 為 `aeb60a4c2ee0fb038b2875951ac9707dc140d1e0dffca33231fa9da9a1fcc51d`。這次單獨重連結 `.runtime/m14/check` 的主程式物件、NPC 與物理核心及 `.runtime/m12/stream` 的世界核心，另以三模組旗標重新編譯 `extensions.cpp` 和 `nav.cpp`。原始請求、回應與執行檔摘要記錄在 `.runtime/m14/nav/evidence/nav_test_bridge.json`、`nav_test_layers_and_link.json`、`nav_test_stream.json`。以上三項測試均通過。上方指令可重新建置相同模組集合，重新連結方式不同會改變執行檔摘要。

| 事件 | 實測 |
|---|---|
| 實例乙正常走橋 | 量化路徑成本 2,001 毫秒，實例甲封鎖前後的乙走廊相同 |
| 甲封路，載入併發數暫設為零 | 舊票 `block_revision` 和 `block_digest` 失效，僅回 3,335 毫秒的安全前綴。串流停在第 2 步，守衛留在 `0,0` 的 [255.5, 35.5, 10] |
| 恢復併發並重試第 3 步 | 沿海岸路線完成搜尋，成本 6,003 毫秒。第 4 步僅有一個同 ID 守衛，歸屬 `1,0`，局部位置 [0.5, 35.5, 10] |

此處成本是量化旅行時間。測試將球形守衛放到安全前綴末端，待路徑可用後，以第一個跨格走廊點換算一個固定步的速度，交由 M12 串流及 M9 物理計算實際位移。[全模組版本](M14_RESULTS.md)重建後已通過相同案例。未驗證 M10 由起點自主步行至終點或完整城市的通行量。

## A06 固定城市導航

[CityNav](../../game/npc/city_nav.hpp) 從每座城市的導航版本建立唯讀圖。全區就緒且沒有額外通行條件時，每次到期查詢都重新投影、反向搜尋分區、執行零啟發值 A* 並回溯完整走廊。角色只取是否完成。更新阻擋層或地圖後須重建圖。需要串流、票據或動態條件時仍使用 `find_path`。

以 `npc,physics` 模組建置 `m14_city_nav_test`，執行 [對照測試](../../tests/test_m14_city_nav.cpp)。Windows x64 單工作編譯後，1,000 名近中級角色在西岸、交界、東岸各一次，加上雙向跨列及封路共 3,003 次查詢，完成判斷、走廊節點順序、成本、分區數與展開數均與 `find_path` 一致。另確認新版封路沒有影響原圖。此處僅驗證導航語意，整體步進時間見 [A06](M14_CITY.md)。
