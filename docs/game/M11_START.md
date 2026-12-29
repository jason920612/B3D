# M11　材質與光線參考實作

開發版提供 D3D12 [光度與白爐校正](M11_OPTICS_GPU.md)以及[陰影圖可見性測量](M11_SHADOW_GPU.md)。方向光深度圖由 CPU 建立，GPU 核對級聯選擇與遮擋比較。

Windows x64 的 `lit` 擷取提供 CPU 參考與 D3D12 分群直接照明，兩者共用 M07 場景、已提交的實例快照及材質候選。M07 的 `unlit` 和 `preview` 保持原後端。原生程式不依賴 Python，以下示範使用工作空間 CLI。先在專案根目錄執行。

```powershell
.\scripts\build_game.ps1 -Modules lighting
$env:B3D_M11_BINARY = '.runtime/game/build/b3d-game.exe'
python -m unittest tests.test_m11_cli
python scripts/check_m11.py
python scripts/check_m11_cluster.py --exe $env:B3D_M11_BINARY
```

建置參數指定獨立目錄時，同步更新測試變數並傳入 `python scripts/check_m11.py --exe <路徑>\b3d-game.exe`。腳本每次新建一份目錄，保留逐項原生請求、回覆、線性附件、像素檢查及診斷，不修改使用者專案。選用 M8 資產需一併啟用 `assets`，跟隨 M10 供電需啟用 `play` 及其相依模組。

指定 `B3D_M11_BINARY` 後，CLI 測試會在暫存工作空間建立清晨與夜晚兩個原生實例。兩份材質共用同一張圖，只有粗糙度覆寫不同。實測夜間關閉聚光燈、改用乾燥候選均使線性附件摘要改變，回退到潮濕候選並恢復供電後重現原摘要，清晨畫面仍與第一次相同。這段測試以固定 tick 驗證世界隔離，未覆蓋 M10 事件流重播。

## 從工作空間查詢同一光路

```powershell
$ws = Join-Path $PWD ("coast-" + [guid]::NewGuid().ToString("N"))
.\b3d.cmd workspace init coast --path $ws --json
$run = .\b3d.cmd game runtime create coast --fixture counter --workspace $ws --json | ConvertFrom-Json
$view = @{world_id="coast"; instance_id=$run.result.items[0].instance_id; tick=0; camera_id="main"}
$views = ConvertTo-Json -InputObject @($view) -Compress
$shot = .\b3d.cmd game render capture coast --views $views --shading lit --width 320 --height 180 --planes '["color","scene_linear","sky","depth_m","instance_id"]' --profile G1 --lighting '{"exposure_ev":0}' --workspace $ws --json | ConvertFrom-Json
.\b3d.cmd game render inspect --task-id $shot.result.task_id --pixel '[160,90]' --view-index 0 --workspace $ws --json
.\b3d.cmd game lighting validate --fixtures '["photometry","furnace","shadow","exposure"]' --profile G1 --workspace $ws --json
```

以 `help game material compile` 查詢材質參數。編譯案例及節點限制見[材質指南](M11_MATERIAL.md)。將回傳的 `candidate` 傳入 `parameters.lighting.candidate`，在同一物件設定 `bindings`，鍵是 M07 清單中的 `draw_key` 或預設的 `*`，值為該候選的材質 ID。未指定的物件取用場景原有 sRGB 貼圖及基色。每次擷取固定候選，回退直接重用前一摘要。無效候選不會替換已發布的畫面。

## 光源與烘焙

以下為 `lighting` 的範例。單位採 m、cd、lx、cd/m2。方向由燈指向受光面，所有色度會正規化到單位 Y。預設光源為方向光及天空。另傳 `environment.sun_direction` 時，其方向由地面指向太陽，`environment.illuminance_lux` 會替換預設方向光的照度。顯式 `lights` 取代整組預設燈。

```json
{
  "lights": [
    {"id":"sun","kind":"directional","direction":[0.4,0.6,-1],"unit":"lx","intensity":2},
    {"id":"beacon","kind":"spot","position":[0,0,7],"direction":[0,-1,-1],"unit":"cd","intensity":400,"inner_deg":12,"outer_deg":25},
    {"id":"sky","kind":"sky","unit":"cd/m2","intensity":0.1,"color":[0.5,0.7,1]}
  ],
  "auto_exposure":true,
  "dt":0.016666666666666666,
  "tau_up":0.5,
  "tau_down":0.25,
  "bloom":0.06
}
```

- 點光源使用 `kind=point` 與 `position`。圓盤、矩形使用 `kind=disk`、`rectangle`，給定位置、方向及 `radius_m` 或 `width_m,height_m`，採 64 點面積積分。天空可指定 `environment_map`，含 `width,height,linear_rgb`，由上往下排列線性 RGB 三元組，用等距圓柱投影按方向取樣，作為天空亮度的倍率。
- `manifest_digest` 選擇 M8 場景。選用 `play_instance` 後，同一世界與 tick 的 M10 供電控制名為 `beacon` 的燈，旋轉步幅由 `spin_rad_per_tick` 設定。檢視副本可用 `offsets_m` 指定各 `draw_key` 的三軸位移。
- `game.lighting.validate` 傳入 `bake=true,view,width,height,lighting` 建立靜態間接候選。以 `lighting.bake_id` 引用回覆的 `bake.task_id`。每個可見三角形的正面和背面各一個獨立 texel，從重心用八條餘弦分布射線估算一次額外表面反射。鍵涵蓋視圖、幾何、變換、遮擋圖集、燈、材質、取樣器及種子。依賴不符時整組停用並標為 `invalidated`。目前只適合同一構圖，無光照 UV 展開、接縫擴張或動態物件探針。
- `scene_linear` 是小端 RGBA16F，RGB 還原時乘 `scene_linear_scale`。另可輸出 RGBA32F 的 `scene_linear_f32`。天空另存 R8_UINT 的 `sky`，其深度及 ID 為零。透明按每條視線的交點排序，採線性預乘合成。曝光以世界、實例、相機、選填的 `history_id` 分開保存，`cut=true` 清除本視圖舊值。速度以去抖動後的前幀中心減本幀中心，另有 `motion_valid`。投影改變、缺前變換或前一畫面不同 ID 時無效。
- `game.render.inspect` 重讀固定快照及烘焙，重算所選像素的各光源、照度、遮擋和表面分量。快照已離開歷史環時只能讀舊附件和清單。整個擷取批次先暫存，完成並檢查取消後才發布，各視圖的曝光在發布後才寫入。

## D3D12 分群直接照明

在上述工作空間明示 `--shading lit --backend d3d12`，可另傳 `--adapter-id` 指定 M07 列出的裝置。需要實體 D3D12 FL12_0、SM 6.0 裝置，找不到時回覆 `CAPABILITY_UNAVAILABLE`。`auto` 保留 CPU 參考路徑。建置時由 M07 使用的 Vulkan SDK 內 DXC 編譯並嵌入計算著色器。

```powershell
$gpu = .\b3d.cmd game render capture coast --views $views --shading lit --backend d3d12 --width 320 --height 180 --planes '["color","scene_linear_f32"]' --lighting '{"exposure_ev":0}' --workspace $ws --json | ConvertFrom-Json
$gpu.result.items[0].cluster
.\b3d.cmd game render inspect --task-id $gpu.result.task_id --pixel '[160,90]' --workspace $ws --json
```

CPU 以 BVH 找到每個像素的可見層，處理材質、陰影可見度、透明權重、面光、天空和烘焙。每 8 × 8 像素按相機前向深度的 `floor(log2(depth_m))` 分層，每組最多 64 個受光樣本。GPU 依實際取樣點求包圍盒和外接球，只剔除確定照不到整組的聚光。點光無明示截止距離，與方向光一律保留。GPU 依光源 ID 每批最多 32 盞，逐點套用反平方、入射餘弦、聚光角分布、陰影及與 CPU 同版的 GGX 能量表，累加線性 RGB。CPU 合成其他光路後才曝光及顯示。零距離或無效 HDR 值會阻止發布。GPU 使用相機相對的單精度，極近光源及高光邊界仍可能有精度差異。

`metrics.backend=d3d12_clustered` 表示選用此路徑。`items[].cluster` 記錄裝置、驅動、著色器摘要、群數、受光樣本數、剔除的群與燈配對數、最大保留燈數、派送次數與配置的緩衝區峰值。`dispatch_gpu_ms` 僅計 GPU 派送的時間戳差，設備無計時支援時為空值。CPU 端工作、傳輸和等待仍計入 `stages`。擷取會保留 RGBA32F 供查詢，`inspect.scene_linear` 讀取實際輸出，`reference_scene_linear` 及 `layers` 是 CPU 重算結果。

`scripts/check_m11_cluster.py` 保存原始請求、回覆和附件。在 GeForce RTX 4060、驅動 32.0.16.1047 上，固定曝光且關閉泛光，逐像素比較兩路 RGBA32F，允許相對差 10⁻⁴ 或絕對差 10⁻⁶。另放一盞背向聚光驗證實際剔除。

| 場景 | 受光樣本 | 剔除配對 | RGB 最大絕對差 |
|---|---:|---:|---:|
| 17 × 19，33 盞點光，末盞純紅 | 323 | 9 | 1.91 × 10⁻⁶ |
| 17 × 19，65 盞點光，末盞純紅 | 323 | 9 | 7.63 × 10⁻⁶ |
| 17 × 19，方向光、聚光與 32 盞點光，四盞點光投影 | 323 | 10 | 7.16 × 10⁻⁷ |
| 65 × 37，主視角另加天空及 120° 硬邊聚光 | 623 | 38 | 7.63 × 10⁻⁶ |
| 193 × 173，分兩次派送 | 33,389 | 551 | 2.24 × 10⁻⁸ |

安裝 Windows Graphics Tools 後，執行 `python scripts/check_m11_cluster.py --exe $env:B3D_M11_BINARY --debug`，或在 D3D12 擷取加上 `--debug`。上述五個案例共六次派送已啟用 D3D12 偵錯層，`items[].cluster.debug=true`，`validation_errors=0`，逐像素比對結果相同。每次派送完成及讀回後檢查 `ID3D12InfoQueue`，若有錯誤或損毀訊息，即以 `INTERNAL_ERROR` 附訊息編號與內容，停止發布。未要求偵錯時 `validation_errors` 為 `null`。這項檢查未啟用額外的 GPU-based validation 插樁。

## 驗收界線

| 條目 | 結果與證據 |
|---|---|
| A01 | [原生校正](M11_OPTICS.md)，白光與紅光、灰卡、方向光及圓盤，最大相對誤差 1.39 × 10⁻⁷。 |
| A02 | [白爐及界面讀值](M11_OPTICS.md)，最大反射 0.988304，最大積分差 0.0000241。 |
| A03 | [CPU 陰影圖集](M11_SHADOW.md)，有效樣本 718,848，誤判 0，最大接觸間隙 0.375 texel。原生擷取套用靜態候選後，燈塔沿 X 移動 3 m 或改變日照均使舊候選失效。 |
| A04 | 原生曝光階躍曲線見 `game.lighting.validate` 的 `measurements.A04.curve`，+1 EV 增益 2，3τ 消除 95.0213%。雙視圖、跳切、取消及編譯失敗隔離由 `scripts/check_m11.py` 驗證。 |
| A05 | 圖集縮減與拒絕通過。CPU 9 × 9 校正圖的 34 盞燈合計 9.25 lx，包含四盞投影點光。D3D12 分群直接照明通過上述小圖比對。跨實例 GPU 配額、完整 GPU 正向管線與 G1 三輪 1080p 效能量測仍待完成。 |

光學與材質校正不涵蓋 GPU 材質圖變體或完整 M10 雙世界示範。從製作端轉入程序材質的操作與獨立測試見 [Blender 副本烘焙](M11_BAKE.md)。
