# Causeway 編輯器路燈試玩

[本輪實測](M20_CAUSEWAY_EDITOR_LAMP.json)使用 Causeway 的兩份原封編輯器。核對 Tk 修改版本、CLI 讀回、原始軟體預覽與試玩執行檔後，分別擷取改動前、改動後和兩張相應的熄燈對照。每條後端共四張，合計十二張。

兩平台實例回報的地面直接照度均從 17.751479 lx 升至 47.337278 lx。Windows 版本從 `0c2dbad6` 到 `5eabd8a0`，Linux 從 `b60e559b` 到 `8f683b25`。下表列出受光區域相對於同版熄燈畫面的 RGB 平均差。

| 平台和後端 | 裝置 | 改動前 | 改動後 |
|---|---|---|---|
| Windows D3D12 | RTX 4060 | 40.7425、23.7521、4.7154 | 16.5521、62.4979、85.8017 |
| Windows Vulkan 1.4.341 | RTX 4060 | 40.7425、23.7521、4.7154 | 16.5521、62.4979、85.8017 |
| WSL2 Vulkan 1.4.335 | llvmpipe 軟體繪圖 | 40.7425、23.7713、4.7592 | 16.5671、62.4983、85.8046 |

Linux 的改動後熄燈對照在原始首幀前推進了兩步。核對時取每份原始軌跡的標頭與第一步，交由同一個試玩程式重播。十二張畫面的擷取步數均為 1，模擬摘要與各自錄製的第一步一致。[實機矩陣](M20_READINESS.md)只將 Windows 兩條試玩計入硬體。此處沒有測得獨立 Linux GPU，亦沒有用試玩結果代替外機實際操作編輯器的證據。

保留原封套件與兩端原始紀錄時，可執行下列只讀核對。重新擷取時依[操作步驟](M20_EDITOR_LAMP.md)選新的輸出名稱，兩端 `capture` 均加 `--first-tick-replay`，索引 SHA-256 為 `551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727`。

```powershell
python -B -X utf8 scripts/m20_editor_lamp.py verify .runtime/m20/causeway --sha256 4fd415d597680cc8b6b3db0a5a7a6e9ba79789a5a18690f7c8bc513f2bdbeb7e
```
