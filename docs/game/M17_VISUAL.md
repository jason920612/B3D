# M17-A08　雨中髮束、旗布及裝飾粒子

[M17 規格](M17.md) · [碰撞研究](research/COLLISION.md) · [收支研究](research/ENERGY.md)

## 設定與取樣

以下為 `game.effects.configure` 的參數片段。世界座標以公尺為單位，Z 向上。每個系統使用相同的步號與 `wind`。旗布是可量測的權威物件，髮束與粒子都是 `cosmetic`，不參與遮擋、施力、液體扣量或任務判定。

```json
{
  "wind": [2, 1, 0],
  "budget": {"particles": 100},
  "systems": [
    {"type":"cloth","system_id":"flag","origin":[0.92,0,1.62],"width":1,"height":0.5,"cols":7,"rows":5,"anchors":[0,7,14,21,28]},
    {"type":"hair","system_id":"hair","guides":32,"segments":4,"length":0.3,"turns_deg":90,"turn_ticks":30,"far_ticks":[15,35]},
    {"type":"particles","system_id":"rain","material":"rain","rate":300,"lifetime":0.32,"direction":[0,0,-4.5],"position":[0.56,0,2.1],"extent":[1,0.3,0.01],"seed":177,"break_count":0}
  ]
}
```

`hair` 預設把綁定點分布在半徑 0.105 m 的頭部赤道。可用 `bindings` 逐根提供相對於 `head` 的局部座標，筆數須符合 `guides`。每顆肩部球以 `shoulders[].offset` 及 `radius` 定義。頭部可由上游提供世界位置和偏航 `head_yaw_rad`，未提供偏航時使用線性轉頭路徑。導引點保留世界位置與速度，受風、重力、`damping` 及前一節方向權重 `bend` 影響，按髮根至髮尾逐節投影至休止長度。若下一個點會進入球內，將方向轉至球面允許的最近方向。此為離散視覺近似，未解髮絲間自碰撞、分段連續碰撞或多個相交球的聯合可行域。

`far_ticks` 為包含起點、排除終點的區間，從系統第一步 1 起算。切換時只清空或重生相鄰導引線間插值的 `fine`，`curves[].x` 及 `curves[].v` 仍逐步積分。可檢查 `yaw_rad`、`stretch`、`root_error`、`wind` 和 `sample_tick`。

## 粒子與裁切

CPU 發射器版本 1 的預設圖由 `emitter`、`wind`、`floor`、`curve`、`transparent` 依序組成。支援單一路徑，省略中段節點即可停用該效果。下例保留風及尺寸、色彩插值，省略地面近似。

```json
{
  "system_id":"sparks","type":"particles","version":1,"material":"spark",
  "seed":71,"direction":[0,0,3],"spread":1.2,"lifetime":0.4,
  "size":[0.012,0.001],"rgba":[[1,0.8,0.2,1],[1,0.1,0,0]],
  "graph":[
    {"id":"birth","op":"emitter","max_output":64},
    {"id":"gust","op":"wind","input":"birth","max_output":64},
    {"id":"fade","op":"curve","input":"gust","max_output":64},
    {"id":"layer","op":"transparent","input":"fade","max_output":64}
  ]
}
```

編譯按 `input` 排序，補上 `input_type`、`space=world` 和 `step_cost`。每節點成本以每步最多處理的粒子數計，取上游與自身上限的較小值。缺上限、循環、孤點、重複算子與型別錯置均拒絕。圖內無回授。每個粒子保留位置、速度、年齡、直徑和 RGBA，尺寸與色彩在壽命內做線性插值。地面節點使用半徑與 `floor_z` 作簡化回彈。系統只輸出透明層資料。

`rate` 為每秒出生數，零碎額度累積至下一步。連續發射以 `position` 為中心，在 `extent` 指定的各軸半幅內取樣。每個 `fracture.break` 在同一步依事件識別去重，於破裂位置發射 `break_count` 顆，預設 12。另可用 `game.effects.trigger` 的 `kind=emit` 及 `payload={"count":16,"position":[0,0,1]}` 單次發射。位置和速度擾動依系統種子及實際出生順序取樣，不依相機數量重複發射。

系統按執行順序共用世界額度。每個系統內，若存活加預計出生數超過剩餘額度，先裁距所有 `views` 都超過 `far_m` 的 `secondary` 粒子與遠端發射請求，再限制本步出生。若剩餘額度已低於近處存活數，依穩定順序保留前段。分別記入 `culled.far_secondary`、`culled.rate_limit`、`culled.budget_shrink`。此排序只在系統內生效。

## 重現與判讀

用 [M17 驗收程式](../../scripts/m17_accept.py) 的 `--only visual` 執行 [m17_visual.py](../../scripts/m17_visual.py)。它對同一旗布重播 45 步，讓 32 根導引線各長 0.3 m，前 30 步轉 90°，第 15、35 步切換遠近。每步用獨立計算的轉角核對髮根，量各段長度偏差，並跟固定近景同一步的尖端及速度比對，避免把自然擺動算成切換跳動。再移除兩個裝飾系統核對逐步權威摘要。另用雙視角重播單次發射、遠近裁切、循環與缺少上限的反例。

輸出 `a08.json` 保存逐步髮根、尖端、風場及權威摘要，`a08.svg` 用第 45 步旗布網格、髮束和雨滴的位置與速度產生診斷正投影。此圖的用途是核對模擬快照，不代表 Blender 或 GPU 渲染驗收。

MSVC 19.44 x64 單獨編譯 `visual.cpp` 和 `deform.cpp`、固定 1/60 秒的實測中，髮根最大誤差與切換相對尖端偏差均為 0 m，逐節長度最大相對偏差為 1.78 × 10⁻¹⁵，三組的旗布逐步資料一致。額度 6 顆時，5 顆遠端與 7 顆近端的同一步請求裁掉遠端 5 顆及近端 1 顆，保留下來的粒子與單視角只發射 6 顆的對照一致。兩項錯誤圖均被拒絕。獨立測試只比對旗布內容，整個權威世界的摘要以 `m17_accept.py` 產生的報告為準。
