# M16 玩家即時日光陰影

Windows x64 的燈塔玩家可直接用 D3D12 硬體追蹤日光。本機預覽 `0816f1cf` 和 `d3ff537e` 的玩家包均已實測，舊版 `17b4d51a` 不含此選項。以下為 RTX 4060 同一開場鏡頭的玩家截圖。可比較守塔人左側的碼頭、人物的衣領和帽沿。兩局都是第 1 步，玩家狀態摘要相同。

| 預設關閉 | DXR 1.1 日光陰影 |
|---|---|
| ![沒有日光陰影的碼頭](../images/m16-island.png) | ![碼頭上出現日光投影](../images/m16-island-dxr.png) |

## 直接試玩

完整解開 `0816f1cf` 的 `b3d-player-windows-x64.zip`，在包含 `b3d-player.exe` 的目錄執行。遊玩不需要 Python 或 Blender。此為本機預覽，未進行對外散布審核。

```powershell
$player = '.\b3d-player.exe'
& $player --capabilities
& $player --backend d3d12 --sun-shadows dxr
```

選用 `--sun-shadows off` 沿用原有畫面，省略此選項的效果相同。選用 `auto` 時 D3D12 會先嘗試 DXR，硬體不足或繪製失敗時可降級。選用 `dxr` 時要求硬體 DXR 1.1 和 Shader Model 6.5，缺少能力回 `CAPABILITY_UNAVAILABLE`。若明確指定 Vulkan 或軟體後端，只有 `off` 或 `auto` 可用，兩者都不開陰影。無視窗模擬只能用 `off`。

結束視窗後檢查 `renderer.sun_shadows.requested`、`active` 和 `reason`，以及 `renderer.fallbacks`。啟用時 `renderer.device.sun_dxr` 列出射線功能、幀數、實例數、投影實例數、投影三角形數、快取和本幀重建的底層結構數，以及追蹤專用緩衝配置位元組數。下例在新目錄保留兩個 BMP，方便同一台機器比對。

```powershell
$out = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString('N')))
foreach ($mode in 'off','dxr') {
    & $player --backend d3d12 --sun-shadows $mode --frames 1 --capture (Join-Path $out.FullName "$mode.bmp")
}
```

## 光線和場景

[玩家](../../game/render/player.cpp)將同一幀的相機相對網格、三角形順序和模型矩陣同時交給光柵器與[硬體加速結構](../../game/render/dx_sun.hpp)。每個裝置獨立持有網格底層結構，網格版本變更即重建。頂層結構每幀按可見實例重建，可納入鏡頭外的投影物件。雨絲與燈塔光束不投影。其他發光實體仍能擋住日光。

[像素著色器](../../game/render/shaders/baseline.hlsl)從朝向太陽的非發光表面向太陽作一次 [TraceRayInline](https://microsoft.github.io/DirectX-Specs/d3d/Raytracing.html) 查詢。依實例和三角形編號排除自身，保留同網格其他三角形和其他實例。任何其餘三角形可雙面遮擋。陰影只移除直接日光，保留環境、點光、霧、天空與 HUD。追蹤結果不寫回遊戲模擬。

本路徑限玩家的不透明常駐幾何及單一平行日光硬陰影。沒有實作透明、遮罩、折射、軟陰影、點光源陰影或跨分區光線。像素使用單精度，未提供超遠距離與次毫米薄片的誤差保證。[獨立射線查詢與雙精度參照](M16_DXR.md)另行驗收。本次未量測 G2。

## 原封 Windows 玩家驗收

### 0816f1cf

測試前後比對玩家 ZIP 與解壓目錄內 65 個檔案，內容未變。15 次命令與 8 份 BMP 均通過驗收。開啟與關閉後的開場鏡頭各自與前版逐位元相同。變動像素數仍為 44,034，21,682 個幾何樣本均符合下表。連續 16 幀後抵達第 24 步，無視窗重播終態相同。這版另驗收了[編輯器內的骨架日光陰影](M16_SKIN_DXR.md)。

```powershell
$candidate = '.runtime/m20/breakwater'
python -B scripts/m16_player_shadow.py "$candidate/離線 測試/windows-x64/player/b3d-player.exe" "$candidate/sun-dxr-recheck" `
    --index "$candidate/packages/index.json" --index-sha256 7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879
```

| 項目 | SHA-256 |
|---|---|
| Windows 玩家 ZIP | `f9d3089e52e3f8a90618a6928fa95cab3e0939ac3e344d97ee99300c5ca10fe7` |
| 原封玩家執行檔 | `ab74f2ff8b600431b82035a8755efd242f964559b0435fdebb1b42c13da3c78f` |
| `.runtime/m20/breakwater/sun-dxr/report.json` | `69abd81c10712d75235706865698c6004ba19acfa38f8a706e632dcc6f298f06` |

### d3ff537e

驗收腳本在執行前後比對指定索引摘要、ZIP、內部清單、授權與完整解壓目錄的 65 個檔案，兩次相符。15 次命令包含 8 份 BMP。關閉及啟用的原始開場 BMP 各自與下節獨立建置的畫面逐位元相同，兩模式相差 44,034 像素。21,682 個投影樣本全部符合下表。連續 16 幀後到達第 22 步，最後一幀重建 0 個底層結構，無視窗重播得到相同終態。視窗按實際時間步進，跨次測試同幀數的模擬步數可以不同。

以下命令從工作樹執行。索引摘要只適用本機候選 `d3ff537e`，輸出須指定新目錄。

```powershell
$candidate = '.runtime/m20/tide'
python -B scripts/m16_player_shadow.py "$candidate/離線 測試/windows-x64/player/b3d-player.exe" "$candidate/sun-dxr-recheck" `
    --index "$candidate/packages/index.json" --index-sha256 c43d1da04fef8a678476fc35eb9b67efb9ffa805f0707160346fb0c47e4e8b9a
```

| 項目 | SHA-256 |
|---|---|
| Windows 玩家 ZIP | `2844ad1c9a429f1e2041f81d0ef54a35c110f32dc9108b28a31a85768b56393e` |
| 原封玩家執行檔 | `dfc2f0352af72d709e6935fce4fd37bb9eab94708c2e632a8fcf1ac8806ca4fb` |
| `.runtime/m20/tide/sun-dxr/report.json` | `e137d129188993712bf3b0ed68b5393c504b6d286c655a3b221e06ab397c28ff` |

## 獨立開發版重建與驗收

從專案根目錄執行，依賴與 [M10](M10_START.md) 的 Windows GPU 建置相同。測試需要有圖形桌面的 DXR 1.1 機器。腳本在新的輸出資料夾寫入報告、每次命令與畫面。

```powershell
.\scripts\build_game.ps1 -BuildDir .runtime/m16/sun/rebuild -Modules assets,physics,play -Target b3d-island -Jobs 2
python -B scripts/m16_player_shadow.py .runtime/m16/sun/rebuild/b3d-island.exe .runtime/m16/sun/recheck
```

在 Windows x64、NVIDIA GeForce RTX 4060、驅動 32.0.16.1047 的 960 × 540 視窗執行[驗收腳本](../../scripts/m16_player_shadow.py)。內建場景預設與 `off` 逐位元相同，開啟後有 44,034 個像素的 RGB 改變。首幀有 458 個投影實例、12,040 個三角形、8 個底層結構，射線專用配置 786,432 位元組。另跑 16 幀，最後一幀重建 0 個底層結構，輸入紀錄由無視窗玩家重播到第 21 步且摘要一致。軟體後端在 `auto` 回報 `backend_not_d3d12`，在 `dxr` 拒絕啟動。沒有在缺少 DXR 的實體顯示卡上測試。

逐像素測試以相同網格的兩個實例充當水平承影板與遮光片。由相機反投影到承影板，再沿日光方向求交。遮光片本身位於取樣視野外。每個狀態單獨啟動玩家，排除邊界 1 mm 的樣本，陰影內各色道與日照預測差容許 2 級，無遮擋處與關閉版容許 1 級。

| 遮光片 | 預測陰影像素 | 預測日照像素 | 超出容許差 |
|---|---:|---:|---:|
| 左側 | 1,353 | 5,834 | 0 |
| 右側 | 1,354 | 5,835 | 0 |
| 移除 | 0 | 7,306 | 0 |

本機報告為 `.runtime/m16/sun/frames/report.json`，SHA-256 為 `4d3eb3132cbfa9cc03c43da738d235732807934f58f9f1997b691216dd0bfe89`。執行檔 SHA-256 為 `9ace42f90c70a17d80b23bf34ad4ced8671893ddfd5a7286d8dc24878184b150`。
