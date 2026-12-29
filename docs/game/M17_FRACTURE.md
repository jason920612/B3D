# M17 預切件的破壞與交接

本頁說明預設分割模式。需要讓碎片繼續飛行、旋轉、撞擊牆面及重撞其他碎片時，請使用含 M9 的[碎片自由飛行](M17_DEBRIS.md)模式。

涵蓋 [M17-P01、A01、A02](M17.md)。實作位於 [fracture.cpp](../../game/effects/fracture.cpp)，重現輸入與判斷式位於 [m17_fracture.py](../../scripts/m17_fracture.py)。驗收函式 `check(run)` 由 M17 共用原生執行器呼叫。以下是操作方式與預期值，實測狀態以該次執行器的輸出為準。

## 原生求解器實測

本機 Windows x64 的 MSVC 以 `/fp:strict` 啟用 `B3D_HAS_PHYSICS`，直接連同 M9 的 `ccd.cpp` 執行上述測例。隔離輸出存於 `.runtime/m17/fracture/results.json`。該測試驅動先去除重複輸入，CLI 排程去重及回滾需另看共用執行器結果。

| 案例 | 觀察 |
|---|---|
| A01 | 分割前後 Izz 均為 2.2，Lz 與動能均為 4.4，線動量為零。卸下插銷後動能為零，牆接觸歷史保留。 |
| A02 | 先耗 9 J，追加 1 J 後一次斷開。M9 與本地掃掠一致，破口無阻擋，左板命中比例 0.44375。等距兩連結以 1 比 2 分攤 9 J，分別入帳 3 與 6 J。拒絕重疊碎片和相鄰區未就緒的交接。 |

## 用兩筆載荷打開木柵

在新實例的 `game.effects.configure` 設定 `systems` 如下。其餘參數沿用 M17 的權威 CPU 設定。

```json
[
  {"type":"fracture","system_id":"gate","entity_id":"fence"}
]
```

依序用以下兩筆 `parameters` 呼叫 `game.effects.trigger`，推進到第 2 步。沿用同一來源與序號重送最後一筆，應只核銷一次。用 `game.effects.inspect` 選取各步的 `gate` 系統。

```json
{"system_id":"gate","entity_id":"fence","tick":1,"source":"fixture","sequence":1,"kind":"load","payload":{"point":[0,0,0],"work_j":9}}
```

```json
{"system_id":"gate","entity_id":"fence","tick":2,"source":"fixture","sequence":2,"kind":"load","payload":{"point":[0,0,0],"work_j":1}}
```

第一步 `bonds.joint.damage_j` 為 9，`sweeps` 的 `gap` 命中連結殼。第二步 `fracture_work_j` 累積 10，連結殼撤下，`gap` 可通過，`plank` 應在路徑比例 0.44375 擊中左板。這裡的連結是質量已分配到兩片木板的可破壞代理。中心的破口來自連結殼失效。兩片有質量的木板仍阻擋各自的位置。

## 變更預切件

使用以下系統替換預設值，改以 `release` 和 `{"anchor":"joint"}` 在第 1 步解鎖，測試旋轉分割。

```json
{
  "type":"fracture","system_id":"gate","entity_id":"fence","omega":[0,0,2],
  "fragments":[
    {"fragment_id":"left","position":[-1,0,0],"radius_m":0.5,"mass_kg":1},
    {"fragment_id":"right","position":[1,0,0],"radius_m":0.5,"mass_kg":1}
  ],
  "bonds":[{"id":"joint","a":"left","b":"right","threshold_j":0}]
}
```

- 座標與速度採世界空間 SI，`velocity` 指整體質心速度，`omega` 是弧度每秒。每塊用 `radius_m` 表示均質球，或用 `half` 三軸半尺寸表示均質盒。預設碰撞殼用世界軸對齊包圍盒。球的質量與慣量按球體計算。每一片的質量已包含固定件分攤。
- 最多 256 塊及 1024 條連結。片與連結 ID 不重複。僅收正尺寸、正質量、殼內部互不重疊、可沿單一軸配對正面積且初始連通的圖。指定總 `mass_kg` 時會核對各片總和。各連結用兩片殼的投影交集取得配對面積，沿法向有間隔時生成橋接盒。直接相接者裂面不施加初始反彈。
- 門檻為零的連結可用 `release` 解開。門檻為正的連結只接受外部已算出的可分配功。依 `weight / (1 + d²)` 正規化分配，`d` 是載荷點到連結中心的距離，以公尺計。逐條限制在剩餘門檻內，未使用的功退回來源帳。每一步在 `work_ledger` 記來源、序號、配額和耗散。沒有把力或衝量直接當成功，也不以相同耗散再扣碎片動能。
- 可傳 `supports` 如 `{"pin":{"fragment_id":"left"}}`，以及 `contacts` 如 `[{"fragment_id":"left","other":"wall","age_ticks":18}]`。支座以 `release` 解除，零預載時反衝量及外功均為零。分割保留牆接觸資料，按片重綁支撐及接觸。非零預載或釋能、相鄰分區未就緒（`neighbors_ready=false` 且必須分割）會回報 `CAPABILITY_UNAVAILABLE`。
- `probes` 接受最多 64 個盒掃掠。每個物件提供 `id`、三維起點 `start`、三維半尺寸 `half` 和沿 +Y 的正距離 `distance`。固定在該步的幾何版本。建置包含 M9 時額外用其 CCD 逐殼比對命中與首次接觸比例，通過者在結果中標示 `m9_verified`。

## 守恆與交接界線

`split.before` 與 `split.after` 保存質量、質心、質心慣量張量、線動量、對世界原點的角動量和動能。用平行軸公式組合各片，分割後按穩定片 ID 遍歷連通分量。偏移為 r 的子體繼承 V + ω × r 和原自旋。雙球例應讀到 Izz 為 2.2 kg·m²，兩個質心的 Y 速度分別為 −2 與 2 m/s，前後 Lz 均為 4.4 kg·m²/s，動能均為 4.4 J。

`fracture.break` 附母子 ID、幾何版本、舊新整體包圍盒、載荷位置、材質、本次斷開連結已核銷的累積功與待失效項目。外圍尺寸不變時兩個包圍盒可以相同，仍須依版本失效。舊母體進入 `tombstones`，新殼與速度分別在 `shells` 和 `bodies`。預設只做分割瞬間交接和指定路徑查詢。選配 `debris` 才會持續更新獨立碎片的姿勢及接觸。跨分區導覽重建及光照快取重建須由消費端另行驗證。此處沒有任意三角網格切割、材料校準或真實 Blender 場景驗收。
