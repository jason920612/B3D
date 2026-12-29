# M16 CPU 分頁與配額驗收

在啟用 `advanced` 的 Windows x64 建置執行以下指令。腳本走原生協議，不讀寫 Blender 專案。每輪建立隔離目錄，指定 `--out` 才另外保存逐幀回覆、執行檔摘要和主機平台。

```powershell
python scripts/m16_pages.py --exe .runtime/game/build/b3d-game.exe --out .runtime/m16/pages/evidence.json
```

## 操作

`game.render.pages` 接受 `width`、`height`、`scene` 和可選的 `camera_path`、`budgets`、`profile`、`audit`。每一筆相機路徑可覆寫相機欄位和整份 `budgets`。透過 `game.render.stream` 也能在相同流程套用分頁結果。每個視圖各自保留滯後狀態，各幀只發布一個版本。配額不夠時不會把部分幾何當成完整世界。

| 欄位 | 單位與行為 |
| --- | --- |
| `scene.triangles[]` | `a,b,c` 世界座標公尺、`uv` 三個二維座標、`primitive_id`、`entity_id`、`material`。選用 `geometry_instance_id`、`interface_id`、`animated`、`deformed`。 |
| `scene.textures[]` | `size` 正方形邊長，`rgba` 依列排列的 8 位元通道。預設線性值、重複包覆，可改 `color_space=srgb`、`wrap=clamp` 或 `normal_map=true`。材質的 `texture` 從 0 索引。 |
| `scene.camera` | `position,target,up` 與 `fov_y_deg`，正交改給 `height_m`。可指定 `near_m`。 |
| `geometry_bytes,texture_bytes,acceleration_bytes,history_bytes` | 預設分別 2、2、2、1 GiB。前兩者為叢集資料和圖集資料的負載配額。後兩者以三角形和像素數估算。 |
| `available_bytes,reserved_bytes` | 先從總額扣掉其他使用者預留額，再按各類上限分配。預設總額 7 GiB。 |
| `strict` | 超出配額回 `RESOURCE_EXHAUSTED`，亦可用 `profile=strict`。 |
| `inject_bad_page,inject_stale_page,device_reset` | 注入校驗錯誤、過期票號或增加世代。前兩者拋棄整個不完整 mip，沿用完整的粗層。 |
| `audit` | 上限 4194304 像素，所有受驗三角形必須在近裁切面前方可投影範圍。啟用後才有覆蓋與紋理差值的驗收意義。 |

靜態網格按實體、幾何實例、介面與材質分組，沿共邊擴展到最多 64 頂點和 124 三角形。只收縮完整內圈，保留外圍與 UV 接縫。遮罩、貼圖、透射、形變、過大法線差異皆保留原細節。平面保留雙精度共邊，非平面簡化使用每次收縮的邊長之和為上界。以最近投影深度及離軸距離估算誤差，超過 1 px 展開，回到 0.7 px 以下才合併。全景光線可能命中畫外物，這條 CPU 路線不作相機視錐或上一幀深度剔除。

圖集每頁有效 128×128，加四邊各 4 texel，尾層縮短邊長。CPU 逐層產生 mip，檢查傳輸內容摘要與世代後才讓追蹤器讀取。跨頁雙線性讀取邊界，明示虛擬 mip 時可在兩層間插值。非駐留層讀取最近完整粗層。回覆的 `content_digest`、`compiler`、`generation`、`geometry_pages`、`texture_pages`、`mips` 和 `page_digest` 可定位使用版本。

資源壓力依序切至幾何細節受限、粗 mip、半數反射、半數探針、停用進階功能。每滿 120 個可恢復幀上調一級，壓力增加立即降級。請查看 `level`、`transitions`、`healthy_frames`。等級 5 回報 `m11` 表示關閉進階效果，由同一 CPU 畫面流程處理，不代表跑過 M11 硬體管線。

## 驗收邊界

- M16-A01 分別投影原始與選定網格，用像素中心和半開邊規則比較逐像素覆蓋層數。封閉斜坡的上下表面與四周逐格相接。圍籬用 257×257 RGBA 棋盤紋和 alpha 條紋。另以同 mip 的完整紋理比對圖集，涵蓋負 UV、包覆、跨頁邊界及相鄰兩層，對照半透明閾值判定。近遠往返另用微凸曲面確認叢集實際切換與恢復。
- M16-A06 僅檢查零配額、逐級恢復及嚴格拒絕。未量測 G2 的三輪 1080p 效能、GPU 暫存或雙版本峰值，未驗證與 M11 權威事件一致。
- 本版本在 CPU 內同步產生圖集和幾何清單，使用來源常駐資料。負載配額不含原始 JSON、CPU 臨時副本與配置器開銷。未實作硬體稀疏資源、GPU 柵欄、跨視圖共用上傳與逐頁非同步排程。逐幀統計不可當作實際顯存用量。

## 本機量測

Windows x64 10.0.26200，`.runtime/m16/check/b3d-game.exe`，SHA-256 `fda32edf0117957eae09afafd59e8595283983167183f479f86f7be03d317eca`。原生 `game.render.pages` 的逐幀回覆存於 `.runtime/m16/pages/evidence.json`。

| 案例 | 結果 |
| --- | --- |
| 三個飽和視角，320×180 | 幾何配額 20,000 B，請求 43,776 B、選用 17,488 B。貼圖配額 150,000 B，請求 995,372 B、選用 33,580 B，最低可用 mip 2。每幀 264,196 次 UV 對照，裂洞、重覆覆蓋、錯世代和遮罩誤判均為 0。 |
| 近景完整配額 | 9 個叢集，610 個來源三角形簡化為 262 個，覆蓋 12,784 個像素。投影誤差上界 0 px，最大線性通道差 0。 |
| 微凸曲面遠近往返 | 22 → 72 → 22 個三角形，投影誤差上界依序為 0.604、0、0.604 px，回到相同清單摘要。 |
| 故障與配額 | 壞頁和過期頁皆遭拒絕，重建時世代 1 → 2。零可用額連降五級，恢復後每 120 幀升一級，共 600 幀。嚴格模式拒絕不足配額。 |
