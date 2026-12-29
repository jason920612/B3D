# M13-A05　雙後端骨架畫面

同一個碼頭機器人有六根骨骼，手肘採混合權重，手掌帶 `grip` 掛點。兩個世界各自播放揮手和指路片段，並套用眼部形變。以下是從 M7 視窗顯示附件直接讀回的畫面。左圖和右圖在不同時間，用來看動作變化。誤差量測使用各後端**同一個世界與時刻**的配對畫面。

| 碼頭第 0 步，Vulkan | 碼頭第 4 步，D3D12 |
|---|---|
| ![手臂側垂](../images/m13-dock-0-vulkan.png) | ![抬手示意](../images/m13-dock-4-d3d12.png) |

## CLI

在 Windows 同時啟用 M7 與 animation 的建置，先以 `game.animation.compile` 編譯片段，再用 `game.animation.play` 的 `start` 指向要預覽的角色。呼叫 [game.animation.inspect](M13_RESULTS.md) 時可同時指定兩個顯示通道。以下範例使用驗收角色，省略工作空間外層協議。

```json
{
  "operation": "game.animation.inspect",
  "targets": ["dock", "ferry"],
  "parameters": {
    "entity_ids": ["signalman"],
    "tick": 4,
    "channels": ["sockets", "vertices", "graphics_d3d12", "graphics_vulkan"],
    "graphics_debug": true
  }
}
```

- `graphics_debug` 預設關閉。啟用前須有對應的 D3D12 偵錯層、Vulkan 驗證層與相容裝置。圖形通道在無視窗建置回傳 `CAPABILITY_UNAVAILABLE`。只選 `sockets`、`bones`、`vertices` 或 `curves` 不需要 GPU。
- `skeleton_ref.indices` 為零起算的扁平三角形索引。影響骨骼、權重、逆綁定、形變曲線沿用 M13。可提供頂點 `normal` 和線性 RGB `color`。目前每面只用一色，最多 64 個量化色。預設法向向負 Y。glTF 骨架匯入會轉換三角形索引及法向，保留不能畫成面的舊頂點取樣資料。
- `result.items[].actors.signalman.pose` 中各圖形通道包含 GPU 頂點、`max_error_m`、`metrics`、`image_path`、`image_sha256` 和相機。每次顯示會在宿主資料根的 `animation/images/` 建立新的 PNG，重驗可用獨立資料根。原本的 `graphics` 仍為獨立 D3D11 比對。

## 量測方式

[計算著色器](../../game/animation/skin.hlsl)一份來源編成 DXIL 與 SPIR-V 並內嵌。每個頂點從綁定位置開始，加上取樣曲線的形變，再逐關節套用逆綁定和當前姿勢，加權合成位置與法向。繪製所用的緩衝區同時供誤差量測，兩者之間不經 CPU 重寫。D3D12 轉換資源狀態後繪製並複製讀回，Vulkan 建立計算至頂點輸入及主機讀取的屏障。兩端等候圍欄完成才讀取。原生視窗使用背景模式，向交換鏈提交並核對 `presented`，PNG 取自要顯示的同一份色彩附件。畫面是正交、朝正 Y 方向的單角色預覽，未涵蓋動畫在完整玩家場景內的連續顯示。

無 M7 宿主與圖形宿主以相同輸入各自編譯並取樣。兩端的姿勢、曲線、掛點及 CPU 頂點須一致。每個 GPU 頂點與 CPU 的三維距離須小於等於 1 mm。另查圖形驗證錯誤、空白幀、缺骨與錯版拒絕後是否保留原動作。影像比較使用 RGB，每像素取三個通道的最大差，容許最多 0.2% 像素超出兩級。此影像容差是本機的額外檢查。

## 實際建置及重驗

Windows x64 需要 Vulkan SDK、DXC 和圖形裝置。驗收腳本用 Pillow 讀取 PNG。每次請選一個新的輸出目錄。

```powershell
& ./scripts/build_game.ps1 -Modules physics,animation -Headless -BuildDir .runtime/m13/skin-stage/cpu -Target b3d-game -Jobs 2
& ./scripts/build_game.ps1 -Modules physics,animation -BuildDir .runtime/m13/skin-stage/gpu -Target b3d-game -Jobs 2
python -B scripts/m13_skin_render.py --headless .runtime/m13/skin-stage/cpu/b3d-game.exe --graphics .runtime/m13/skin-stage/gpu/b3d-game.exe --output .runtime/m13/skin-stage/recheck
```

[驗收程式](../../scripts/m13_skin_render.py)保留 `character.json`、每次原生請求、回應、PNG 與 `report.json`。首輪使用 `.runtime/m13/skin-stage/checked/` 的圖形執行檔與著色器副本，保留原建置目錄供後續增量建置。RTX 4060 上，D3D12 及 Vulkan 都開啟除錯，12 次顯示零驗證錯誤。兩個世界各取第 0、1、4 步，每個姿勢 1,080 個頂點、1,980 個三角形。

| 觀察 | 首輪結果 |
|---|---|
| 六組掛點和姿勢 | 無 GPU 及圖形宿主完全一致。碼頭掛點高度從 0.602925 m 升至 1.507973 m |
| 12,960 個 GPU 頂點 | 最大誤差 0.000243 mm |
| 六組 512 × 512 畫面 | 共 1,572,864 像素，10 個像素相差一級，其餘 RGB 一致 |
| 缺骨、越界、不完整三角形 | 拒絕編譯。運作中的角色換用另一圖時回傳 `REVISION_CONFLICT`，原圖與姿勢仍有效 |
| 輸出 | `.runtime/m13/skin-stage/proof01/report.json` 的 SHA-256 為 `2fe7bed92d10eb3d7d48dfb7d0e8c7bc21ad9adbe27abdbea009f392f7bd9871` |

## 從解壓後的編輯器驗收

本機候選 `0816f1cf` 已在 Windows 與同機 WSL 的原封編輯器宿主重驗。核對兩份編輯器壓縮檔、解開後的宿主和發行索引，索引 SHA-256 為 `7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879`。Windows 在兩個後端呈現的 12 張圖都與首輪對應的 PNG 逐位元相同。最大 GPU 頂點位置誤差仍為 0.000243 mm。Linux 原生 CPU 的圖摘要與 Windows 相同，六組姿勢資料一致，掛點及頂點最大位置差都是 0 m。未測 Linux 圖形管線或獨立乾淨實機。

| 原始報告，相對於 `.runtime/m20/breakwater/` | SHA-256 |
|---|---|
| `skin-windows/report.json` | `e4b24c78b6bd65420ab80982ddd7b1d595ceeddcf170d785710853722e3de119` |
| `skin-linux/report.json` | `0d117f00c8f09f084a8111b8bc557ef5ef3ff156fc99c65b6c7d71591c463279` |

以下以新的輸出目錄重驗。圖形端傳入包內宿主。WSL 以 Linux 端的原生執行檔作 CPU 對照，使用另一份可寫目錄。此模式不需 Pillow。設定 `--reference` 時載入已測的角色並讀取其完整回應，比對跨平台掛點和位置，另報告 Python 讀回後數值一致的姿勢數。

```powershell
$base = '.runtime/m20/breakwater'
$editor = "$base/離線 測試/windows-x64/editor/.runtime/game/build/b3d-game.exe"
python -B scripts/m13_skin_render.py --headless .runtime/m13/skin-stage/cpu/b3d-game.exe --graphics $editor --output "$base/skin-windows-repeat"
```

```bash
base=.runtime/m20/breakwater
editor="$base/離線 測試/linux-x64/editor/.runtime/game/build/b3d-game.exe"
python3 -B scripts/m13_skin_render.py --headless "$editor" --cpu-only --reference "$base/skin-windows-repeat" --output "$HOME/skin-linux-repeat"
```
