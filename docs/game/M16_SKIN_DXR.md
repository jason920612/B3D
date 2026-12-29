# M16-P02 骨架動畫的硬體日光陰影

透過 `game.animation.inspect` 可讓同一幀的 GPU 變形頂點同時供繪圖和硬體射線追蹤。下圖是 D3D12 呈現後的原始 512 × 512 PNG。上排為[碼頭機器人](M13_SKIN_RENDER.md)，下排用同一骨架內的兩塊板量測光源、形變和陰影位置。紅色遮片的兩根骨骼權重為 0.25 與 0.75，投影沿右下方移動。

| 碼頭第 0 步 | 碼頭第 2 步 |
|---|---|
| ![手臂下垂](../images/m16-signalman-dock-0.png) | ![機器人抬手並眨眼](../images/m16-signalman-dock-2.png) |
| ![遮片在左，陰影位於下方](../images/m16-sail-dock-0.png) | ![遮片向右移動並旋轉，陰影跟隨](../images/m16-sail-dock-2.png) |

## 使用方式

在 Windows 圖形宿主用 `game.animation.compile` 和 `game.animation.play` 準備角色。下例適用於驗收腳本產生的兩個預覽世界。使用 `graphics_d3d12` 取得一般圖像，`graphics_d3d12_dxr` 需要 DXR 1.1 和 Shader Model 6.5。無圖形宿主收到此請求會回 `CAPABILITY_UNAVAILABLE`。開啟 `graphics_debug` 另需 Windows Graphics Tools。

```json
{
  "protocol": "1.0",
  "request_id": "skin-sun-2",
  "operation": "game.animation.inspect",
  "targets": ["dock", "ferry"],
  "parameters": {
    "tick": 2,
    "entity_ids": ["actor"],
    "channels": ["sockets", "vertices", "graphics_d3d12", "graphics_d3d12_dxr"],
    "graphics_debug": true
  }
}
```

在回應的每個 `actors.actor.pose.graphics_d3d12_dxr` 可讀取 PNG 路徑、相機、GPU 頂點及與 CPU 參照的最大位置差。若同一世界、角色、圖及播放實例保有前一步快照，控制器會在同一裝置依序繪製前一步與本步。否則只繪製本步。切換動作重開時不延用上一次播放的姿態。

| 觀察欄位 | 用途 |
|---|---|
| `metrics.skin_mesh_digest` | 核對綁定頂點、索引及材質貼圖是否相同，不含動畫姿態。 |
| `metrics.device.sun_dxr` | `vertex_source=skin_gpu` 代表同幀變形輸出。核對 `rebuilt_blas`、`frames`、`triangles` 和內嵌的 `pixel_shader_sha256`。 |
| `metrics.display_sha256` | 最終顯示附件的 RGBA 摘要。與 PNG 解碼後的位元組核對。 |
| `metrics.previous_display_sha256`、`metrics.previous_sun_dxr` | 有相鄰姿態時，核對前一幀是否對應上一次獨立查詢的結果。 |

## 資料與同步

[M13 計算著色器](../../game/animation/skin.hlsl)將骨骼、形變曲線與權重套用到綁定頂點。寫入結束後，把同一份 32 位元組步距的 [GPU 頂點緩衝](../../game/render/dx_skin.hpp)切換到頂點與非像素著色器的共用讀取狀態，需讀回時再加複製來源。此狀態組合依循 [Microsoft 的 DXR 三角形輸入規格](https://learn.microsoft.com/en-us/windows/win32/api/d3d12/ns-d3d12-d3d12_raytracing_geometry_triangles_desc)。

同一條佇列按順序建立[底層與頂層加速結構](../../game/render/dx_sun.hpp)，在各次建置之間及進入光柵化前插入 UAV 屏障。當姿態改變但綁定幾何未變時，底層資源可以重用配置，當幀仍從 GPU 頂點重建內容。CPU 頂點只用於查驗。射線使用同一模型矩陣與索引，只忽略發出射線的三角形，其他同一實例的三角形仍可遮擋。陰影移除平行光直射，保留環境項。此變體配對內建頂點及像素著色器，若工作區啟用不匹配的自訂 DXIL 會回報缺乏相容變體。

## 驗收

Windows x64、RTX 4060、驅動 32.0.16.1047，D3D12 偵錯層開啟。兩個世界各播不同動作，兩套骨架各採第 0、1、2 步。每份圖形結果都確認已呈現且無 D3D12 驗證錯誤。兩組重開動作也確認不沿用前一播放實例。

- 碼頭角色含 1,080 個頂點和 1,980 個三角形，六個姿勢的 CPU 和 GPU 頂點最大距離為 2.713 × 10⁻⁷ 公尺。各次 GPU 圖形檢視與無視窗宿主的骨骼、曲線、掛點和頂點摘要一致。
- 解析案例的承影面位於 Y=0，遮片位於 Y=−0.6 m。光源方向以 (−0.42, −0.8, 0.55) 正規化。預期投影往 X、Z 分別偏移 +0.315 m、−0.4125 m。從骨骼輸入與像素中心獨立反算落點，排除 0.1 mm 邊界帶 66 個樣本。核對 676,613 個日照、8,464 個陰影及 8,457 個前景樣本。白色承影板的日照與陰影各色道預測為 229 和 89。693,534 個有效樣本的最大色道誤差為 0。碼頭影心 X 依序為 238.61、290.23、350.27 像素，渡船則為 349.49、339.14、284.79 像素。
- [一般玩家](M16_PLAYER_DXR.md)的預設及啟用陰影開場 BMP 分別與 `d3ff537e` 玩家逐位元相同。16 幀後第 22 步的權威結果與無視窗重播一致。一般玩家維持原本靜態網格快取。
- WSL2 Ubuntu 無圖形宿主以相同兩套骨架取得 12 份 CPU 姿勢。與 Windows 無視窗宿主逐份比對，骨骼、曲線、掛點及 6,528 個頂點的最大差異為 0。四次不支援的 DXR 請求皆以退出碼 3 拒絕，原姿勢保持不變。未測 Linux 圖形輸出。

本次涵蓋 Windows 獨立動畫預覽的單角色自遮擋，未涵蓋多角色相互投影、分區邊界、透明材質及 G2 效能。相鄰兩幀在一次查詢內共用裝置，各次查詢與不同實例各自建立裝置。沒有把測試角色加入燈塔關卡。

## 0816f1cf 原封 Windows 編輯器

以原封 Windows 編輯器內的 `b3d-game.exe` 實際執行上述兩個世界的 12 組姿態。圖形輸入和報告都放在封裝外，另用無圖形建置比對權威姿勢。測前測後核對 ZIP 及解壓清單中的 2,175 個檔案，內容不變。12 份 DXR PNG 分別與獨立建置輸出逐位元相同。解析測量仍有 693,534 個有效樣本，最大色道差 0。機器人頂點最大誤差為 2.713 × 10⁻⁷ 公尺。

下方命令使用同一批候選資料，另須本頁的無圖形建置與新的輸出目錄。程式直接呼叫編輯器內附原生宿主，未透過桌面面板操作。

```powershell
$candidate = '.runtime/m20/breakwater'
python -B scripts/m16_skin_shadow.py --graphics "$candidate/離線 測試/windows-x64/editor/.runtime/game/build/b3d-game.exe" `
    --headless .runtime/m16/skin-shadow/cpu/b3d-game.exe --output "$candidate/skin-dxr-recheck" `
    --index "$candidate/packages/index.json" --index-sha256 7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879
```

| 項目 | SHA-256 |
|---|---|
| Windows 編輯器 ZIP | `a02fdbb5fb73e49cfacf915a08119f84b27414db7621ec1af61c3494d34c425b` |
| 原生圖形宿主 | `d94746595cd00a4e76f316fe54f502ed84f2801a994996e197cbfe3aa9ffdf9f` |
| `.runtime/m20/breakwater/skin-dxr/report.json` | `3bb16dce3ed3111cdd936955e87766a7ff5eba9f40d728782244b1f6432c37ff` |

## 獨立建置與重驗

從工作樹執行。驗收使用 Python 3.11 以上和 Pillow。請指定新的輸出目錄。

```powershell
$d = '.runtime/m16/skin-shadow'
& .\scripts\build_game.ps1 -Headless -BuildDir "$d/cpu" -Modules physics,animation -Target b3d-game -Jobs 2
& .\scripts\build_game.ps1 -BuildDir "$d/build" -Modules assets,physics,play,animation -Target b3d-game,b3d-island -Jobs 2
python -B scripts/m16_skin_shadow.py --graphics "$d/build/b3d-game.exe" --headless "$d/cpu/b3d-game.exe" --output "$d/recheck"
python -B scripts/m16_player_shadow.py "$d/build/b3d-island.exe" "$d/player-recheck"
```

[雙世界驗收腳本](../../scripts/m16_skin_shadow.py)與 [WSL 無視窗腳本](../../scripts/m16_skin_headless.py)各保留原始請求和回應。本機報告以 `.runtime/m16/skin-shadow/` 為根。

| 報告 | SHA-256 |
|---|---|
| `run01/report.json` | `1267ff33989109a5b383d20184a5a6c5abce2412cd8cb4879ff710a90af55fe2` |
| `player01/report.json` | `e1a1ec7e1fdd440bc11d7039d34e3d8b23806fc60e2f01968b110e394b89a03d` |
| `linux-check/run/report.json` | `d23eb000582c7beb89ccee35d562b64c16431f39725dfc3f1e47bf834e921730` |
| `linux-check/compare.json` | `d973cc78ed71897419812f3aa107031197dedd4042333da4cc276c2d50de4a6b` |
