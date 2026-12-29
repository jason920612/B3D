# M20 可攜世界與平行重建

新生成器將 [Causeway 的塔門和燈籠](M20_CAUSEWAY_WORLDS.md)分別匯入 M8，再以 `game.asset.compile` 的 `release=true`、`portable=true` 編譯。每次執行都在新的私有子目錄工作。多個工作可以共用暫存父目錄，也可以使用不同磁碟或不同目錄深度。每個發行工作空間仍須獨立，工具拒絕覆寫既有的資產目錄。

塔門和路燈各自固定來源修訂後，生成器用[一個批次任務](M08_BATCH_COMPILE.md)傳入 `sources_by_world`，以兩個工作執行緒同時編譯。發行端會逐一檢查回覆順序、來源識別與清單，兩份都符合才會將內容帶入封裝工作空間。

[批次整合結果](M20_BATCH_WORLDS.json)與[原本各自編譯的結果](M20_PARALLEL_WORLDS.json)中，兩個世界的 `worlds` 欄位完全相同。Windows 與同機 WSL2 各執行六個程序，兩端皆以相同目標格式產出。舊版 Causeway 也以凍結快照及原索引複驗，結果與首輪 `causeway-worlds.json` 相同。

## 單獨重建

在專案根目錄執行。選用的 `--work-root` 應為既有可寫入的父目錄，省略時使用系統暫存目錄。

```text
python -B scripts/m20_causeway_worlds.py --source . --work-root .
python -B scripts/m20_causeway_worlds.py --source . --index <新候選的索引檔>
```

第一個命令輸出 JSON，第二個命令還會核對索引內容摘要、入口與三個世界的選擇，重新計算兩個 M8 世界的版本及內容摘要。可重建的三個層次如下。

| 欄位 | 含義 |
|---|---|
| `source_sha256`、`gltf_sha256` | 固定的幾何配方和兩份生成的 glTF 位元組 |
| `portable_sources` | 每個世界的 M8 可攜來源識別。編譯器仍從匯入時的本機版本讀取資料，生成器核對清單中的 `source_identity=b3d.portable/1` 與來源版本 |
| `scene_sha256`、`worlds` | 移除發行識別後的場景摘要，以及包含世界版本的實際發行內容摘要 |

改用可攜識別時，舊版和新版的場景摘要相同，世界版本與含有該版本的發行內容摘要則會改變。既有候選的索引與世界檔保留原值。只有使用新版生成器時會寫出 `portable=true` 和 `portable_sources`。

## 封裝與雙目錄比較

`scripts/m20_tide.py` 支援以 `--profile breakwater --previous causeway` 建立後續候選快照。這條路徑要求新版生成器。原生工作目錄、發行工作空間和副本名稱分開，M8 編譯不再共用固定子目錄。封裝先在系統暫存目錄編譯，隨後於該份建置目錄下另開子目錄重算。重建工具 `scripts/m20_foundry_rebuild.py compare` 會各自核對部署的世界檔，並逐項比較兩份來源識別、glTF、場景、版本與內容。跨程序及跨平台檢查見[平行驗收](M20_PARALLEL_WORLDS.md)。

## 舊快照相容

只對 SHA-256 為 `dfcb370c1d09dc6a2c53e0f23844fa2d623dc8e16d52670fa81fd66d0db5e9ff` 的凍結生成器保留舊演算法。其他未核准的生成器直接拒絕。舊版需在原機器使用原始暫存位置，獨占烘焙子目錄且不傳 `--work-root`。若有同名工作區，工具會停止，並保留該處所有檔案。

```text
python -B scripts/m20_causeway_worlds.py --source .runtime/m20/causeway-build/source --index .runtime/m20/causeway/packages/index.json
```

舊版主建置及副本已依原始索引個別複驗，結果與原先的 `causeway-worlds.json` 相同。以新版工具將兩份凍結建置的完整 A05 比對輸出至另一個暫存目錄，結果與[原始報告](M20_CAUSEWAY_REBUILD.json)逐位元相同，SHA-256 為 `49262e5ff7e2f8bc51bf12f9baa28a78932fe1a4795d5a7d073c0bf0488a53bf`。此次新模式驗收涵蓋 M8 世界重建，沒有另建整套新發行包。
