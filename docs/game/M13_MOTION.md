# M13 動畫圖、抓握與位移

在啟用 `animation` 和 `physics` 的建置執行下列命令。它在獨立暫存目錄透過原生協議編譯片段、啟動角色，依 tick 改變目標並讀回姿勢。腳本會把掛點、鏈長、M9 意圖與碰撞回傳寫入指定報告。

```powershell
python scripts/m13_check.py --only motion --exe .runtime/game/build/b3d-game.exe --output .runtime/m13/motion.json
```

## 讓守衛從待機進入步行

以下為 `game.animation.compile` 的 `graph_ref` 範例。完整骨架、片段及操作順序可查閱 [M13-A02 測試](../../scripts/m13_motion.py)。

```json
{
  "entry": "idle",
  "max_transitions": 1,
  "states": {
    "idle": {"clip_index": 0, "rate": [0, 1]},
    "walk": {"clip_index": 0, "rate": [1, 1]}
  },
  "transitions": [
    {"from": "idle", "to": "walk", "input": "speed", "op": "gt", "value": 0.5, "sync": true}
  ]
}
```

狀態以物件鍵命名。條件依陣列順序選第一個符合者，支援 `eq`、`lt`、`gt`。每步至多轉場 1 至 32 次，預設一次。`sync` 保留原有時鐘，未設定則從片段起點開始。`rate` 是固定步進倍率的分子、分母，支援 0 到 16 倍。取樣時間取整到已到達的取樣 tick，根位移加總本步跨過的各段。可用 `speed_clip` 和 `full_speed` 依 `inputs.speed` 混合第二個片段。

`layers` 依陣列順序混合局部旋轉，欄位為 `clip_index`、`weight`、`mask` 和 `additive`。可用 `input` 指定權重來源。`mask` 為骨 ID 陣列，省略或空陣列會影響所有骨頭。加成旋轉以該片段首幀為參照。可選的 `nodes` 宣告資料依賴，編譯器檢查 `id`、`inputs` 和 `delay_ticks`，拒絕無延遲資料環。執行期使用上述狀態與層，沒有通用節點程式執行器。

## 抓握與移動平台

以下為 `game.animation.play` 的 `inputs` 片段，長度以公尺為單位，向上為 +Z。

```json
{
  "speed": 1,
  "physics": {
    "bodies": [
      {"entity_id": "lift", "mode": "kinematic", "position_m": [0, 0, -0.1],
       "velocity_mps": [0, 0.3, 0], "shape": {"kind": "box", "half_m": [3, 3, 0.1]}}
    ]
  },
  "ik": [
    {"id": "arm", "chain": ["shoulder", "elbow", "hand"], "target_m": [0.6, 0, 1.4],
     "pole": [0, 0, -1], "support_id": "lift", "weight": 1}
  ]
}
```

目標與彎曲方向採角色局部座標。指定 `support_id` 會在首次匹配時將接觸點轉入支撐物局部空間，再依位置和偏航角更新。修改同一支撐物上的抓握位置時先清除 `support_id` 解鎖。移除支撐物後權重每步減少 0.25。呼叫者可逐步修改 `weight` 混合端點和彎曲方向。三骨鏈用解析解，較長鏈使用 FABRIK。`iterations` 預設 12，最多 64。`max_angle_rad` 限制相鄰骨段最大轉角。讀取 `pose.ik.arm` 可見末端、殘差、實際鏈長及迭代次數。IK 僅更新顯示姿勢與掛點。

`movement_owner` 設為 `animation` 後，控制器會擷取片段的根位移，或使用明示的 `inputs.root_delta`，禁止同時指定 `move`。角色第一次求解時根據 `inputs.physics` 建立角色專屬的 M9 世界，若缺少角色膠囊則由腳底座標建立。未提供場景時使用無重力空世界。`body_updates` 可依外部物體 ID 指定其位置。請查閱 `pose.motion.intent`、`applied_delta`、`blocked_delta`、`support_id` 和 `stride_scale`。步幅比例排除平台帶動量，受阻差額不會帶入下一步。

這條路徑直接呼叫 M9 固定步進。各動畫角色保存自己的世界快照，無法藉此互相推擠或修改另一個已啟動的物理實例。`sync` 只同步時鐘，未對齊不同片段的異名步態標記。測試的判定條件與實際執行結果分開記錄，請以該建置的報告為準。
