# M09-A03　任意固定轉軸的箱體掃掠

[原始條件](M09.md)要求薄門繞端點整圈，連續查出中途碰撞。這次擴充到任意固定世界方向、直線移動中的軸心與多圈掃掠，另測離開後再進入、同時接觸與低預算。實測結果見[查詢及來源摘要](M09_ROTATION.json)。範圍為 Windows x64 的隔離 MSVC Release 宿主，與[能量驗收](M09_ENERGY.md)共用同一份執行檔。

## 從 CLI 查第一次接觸

依[原生物理測試場](M09_START.md)建立包含 physics 的遊戲宿主。以下範例用新的可寫工作目錄，在世界 +Y 方向繞端點旋轉一圈。物件最初沿 +X 指向外側，第一次掃到下方的球。

```powershell
$ws = './m9-axis-lab'
python -B -m b3d schema game physics query --json
python -B -m b3d workspace init lab --path $ws --json
$scene = '[{"entity_id":"target","position_m":[0,0,-1.5],"shape":{"kind":"sphere","radius_m":0.05}}]'
python -B -m b3d game physics configure door --bodies $scene --workspace $ws --json
$q = '[{"query_id":"door","kind":"sweep","mode":"closest","origin_m":[0,0,0],"shape":{"kind":"box","half_m":[1,0.01,0.01],"offset_m":[1,0,0]},"delta_m":[0,0,0],"rotation_axis_world":[0,1,0],"angle_rad":6.283185307179586,"duration_s":0.016666666666666666}]'
python -B -m b3d game physics query door --queries $q --workspace $ws --json
```

`configure` 回覆的 `capabilities.query_sweep` 宣告探針、轉軸與目標種類。每筆掃掠的 `rotation_axis_world` 接受長度為三的非零向量，自動正規化。顯式轉軸限箱體探針，搭配必填的有號 `angle_rad`，轉向遵循右手定則。目標可為球、直立膠囊、箱或靜態三角網格。省略轉軸時沿用繞世界 Z 軸的查詢。零軸、維度或數值錯誤回 `INVALID_ARGUMENT`，不支援的探針回 `CAPABILITY_UNAVAILABLE`。

`origin_m` 是軸心起點。初始姿態先繞 Z 轉 `yaw_rad`，再對局部偏移和箱體各基底一同施加繞世界軸的旋轉。軸心於查詢持續時間內等速走完 `delta_m`。顯式軸的回覆 `motion` 保留正規化方向、角速度、有號圈數及平移。上述範例首觸時間約 0.004060535 s，接觸角為 arccos(0.06 / 1.5)。法向由被查詢的球指向探針。

## 如何判讀結果

- 斜軸箱體與球在箱的局部座標取最近點。膠囊中軸線段在局部箱面處分段，各段求最短平方距離。中軸已穿入時用面與稜的分離軸決定方向。
- 兩個箱體檢查六個面軸及九個稜叉積軸。第一次接觸的見證點取自裁切後的稜。靜態三角面使用箱面、三角面、稜叉積軸和三角形裁切。
- 固定投影方向 n，角速度 ω、軸心到最遠角點上界 R。投影加速度的上界為 |n × ω| |ω| R。用此界乘以區間長度平方再除以八，保守外擴兩端投影。證明分離才略過該區段，其餘依時間二分。斜軸在有交集的上端點回覆見證，括區寬度至多 10⁻¹¹ s，區間內相對位移上界至多 10⁻⁸ m。不能完成認證時回 `EXECUTION_FAILED`，理由 `PHYSICS_UNRESOLVED`。
- 這是唯讀的單段運動查詢。固定步進、關節、車體和箱體世界狀態仍採用 yaw。多段變軸軌跡、任意初始俯仰與三軸剛體姿態積分不在本次範圍。掃到多個目標可選 `mode=all`。本次驗證的同時接觸是同一探針與兩顆球，未測多扇動態門共同求解。

## 驗收與重現

```powershell
$env:B3D_M9_EXE = (Resolve-Path '.runtime/game/build/b3d-game.exe').Path
foreach ($backend in 'sweep','reference') {
    $env:M9_BACKEND = $backend
    $env:M9_EVIDENCE_DIR = Join-Path '.runtime/m9' ("axis-" + [guid]::NewGuid())
    python -B -X utf8 scripts/m9_rotation.py
    if ($LASTEXITCODE) { throw "rotation $backend" }
}
Remove-Item Env:M9_BACKEND
Remove-Item Env:M9_EVIDENCE_DIR
python -B -X utf8 -m unittest tests.test_m9_ccd tests.test_m9_query
```

[驗收程式](../../scripts/m9_rotation.py)在兩個後端各送出 33 筆原生請求。每邊六組測試通過，11 組首觸角的最大絕對誤差約 2.401 × 10⁻⁹ rad，解析值皆在回傳時間區間內。固定三主軸、反轉、兩圈、初始 yaw 加斜軸平移、四種目標及再次進入均有解析參照。起點貼面向外時，原接觸列於 `initial_touch`，後段再次接觸才列於 `hits`。另測外側球、距側面多 10 微米的球、同時接觸的穩定排序，以及預算為 1 和非法要求後的 tick、事件和世界摘要。舊有 12 項 CCD 與 query 測試通過。

兩個後端共用近相求交。相同結果證明兩條入口一致，解析角度提供獨立數值參照。舊版 [M09-A03](M09_RESULTS.md) 兩公尺長薄門的世界步進反例仍使用原本繞 Z 的設定。此處為便於交換座標軸，查詢測例使用長 2 m、橫截面 0.02 × 0.02 m 的細箱。
