# Estuary 編輯器路燈試玩

[實測紀錄](M20_ESTUARY_EDITOR_LAMP.json)對應發行組 `870b9c65`。兩平台先從原封編輯器完成 Tk 編輯、編譯、試玩和 CLI 重讀。另從同版封裝解出試玩程式，對照改動前、改動後及兩次熄燈，三條路線共十二張畫面。

兩平台的地面直接照度均由 17.751479 lx 上升至 47.337278 lx。Windows 的來源版本從 `c11b0db3` 變為 `5bfda72f`，Linux 從 `802e351f` 變為 `bd985460`。下表列出受光區域相對於同版熄燈畫面的 RGB 平均差。

| 平台與後端 | 裝置 | 改動前 | 改動後 |
|---|---|---|---|
| Windows D3D12 | RTX 4060 | 40.7425、23.7521、4.7154 | 16.5521、62.4979、85.8017 |
| Windows Vulkan 1.4.341 | RTX 4060 | 40.7425、23.7521、4.7154 | 16.5521、62.4979、85.8017 |
| WSL2 Vulkan 1.4.335 | llvmpipe 軟體繪圖 | 40.7425、23.7713、4.7592 | 16.5671、62.4983、85.8046 |

Linux 的改動前有光錄製在首幀前推進兩個時間步。為了讓比較對齊，十二份錄製都以原始標頭與第一步輸入重播，確認擷取時間步為 1 且模擬摘要符合錄製的第一步。十二份 BMP 的 SHA-256 均與 [Causeway 的同平台、同後端、同條件畫面](M20_CAUSEWAY_EDITOR_LAMP.json)相同。該結果限於路燈測試所見的首步畫面。

本輪只有 Windows 兩條試玩路線列入本機硬體。[交付矩陣](M20_READINESS.md)另列獨立主機與外機編輯器資格。保留兩平台原件後可執行下列只讀核對。重新擷取時依[操作步驟](M20_EDITOR_LAMP.md)選用新目錄，兩端 `capture` 均加 `--first-tick-replay`，索引 SHA-256 為 `f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674`。

```powershell
python -B -X utf8 scripts/m20_editor_lamp.py verify .runtime/m20/estuary --sha256 c44b395b6d42c682b359b1d339b2dc6bcd8a9b2be8879549bb909cf3d768ad07
```
