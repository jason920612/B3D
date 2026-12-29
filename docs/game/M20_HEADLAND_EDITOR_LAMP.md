# Headland 編輯器路燈與 M5 地圖

M20-A04 驗收沿用[原包編輯器量測](M20_EDITOR_LAMP.md)。從兩平台的 editor 包分別啟動 Tk，編譯並試玩路燈，規劃與提交修改後再編譯、再試玩。另啟 CLI 核對最新場景、兩個已啟動的實例及其照度，並從同一包另取副本重播。路燈模型為 `street_lamp.gltf`，與海島任務的燈塔光源分開。

## 版本與光照

[路燈實測記錄](M20_HEADLAND_EDITOR_LAMP.json)保留每次編譯的來源版本、清單、實例及裝置資訊。Windows 版本從 `cbe44bfd` 到 `d7f2e1a4`，Linux 從 `b72eb372` 到 `6640c47e`。路燈從 (-10, 29, 2.6) 公尺移至 (-10, 35, 2.6) 公尺，暖光 120 cd 改為冷光 320 cd，兩端正下方的直接照度均由 17.751479 lx 升至 47.337278 lx。

各版另做一份僅將光強改為零的對照。在原定的地面區域量測 2,400 個像素，有光減去無光的平均差如下。表內為 8 位元 RGB 值，照度另由遊戲實體讀回。

| 試玩後端 | 裝置 | 暖光 RGB 平均差 | 冷光 RGB 平均差 |
|---|---|---|---|
| WSL2 Vulkan 1.4.335 | llvmpipe (LLVM 21.1.8, 256 bits) | 40.742、23.771、4.759 | 16.567、62.498、85.805 |
| Windows D3D12 | NVIDIA GeForce RTX 4060 | 40.742、23.752、4.715 | 16.552、62.498、85.802 |
| Windows Vulkan 1.4.341 | NVIDIA GeForce RTX 4060 | 40.742、23.752、4.715 | 16.552、62.498、85.802 |

## 地圖與畫面

[地圖及畫面對照](M20_HEADLAND_EDITOR_MAP.json)從[來源快照](M20_HEADLAND_SOURCE.json)核對路燈模型與六份 M5 來源，再從 `island_cooked.hpp` 接回內嵌 JSON。四份原始軟體預覽和十二份後端輸出的地圖欄位均與內嵌資料一致，地圖內容 SHA-256 為 `e3f438c2f8c1de12fa8ad3a17ddcb5402128d4ca113cbf39b5d3e899cbadf261`。生成過程另見[雙目錄重編](M20_HEADLAND_REBUILD.md)。

兩端包內試玩程式的摘要均與[Seawall](M20_SEAWALL_EDITOR_LAMP.md)不同。在相同平台、裝置、驅動、後端及路燈輸入下，三條路線各四張 960 × 540 畫面的 RGB 逐像素相同，比對時忽略 BMP 檔頭及 alpha。這說明路燈在首步視角的呈現維持一致。單憑這十二張畫面無法判定新地圖各處的幾何是否正確。

## 取樣與重算

為處理[前版](M20_SEAWALL_EDITOR_LAMP.md)曾在第一幀前推進多步的情形，本次使用 `--first-tick-replay`。工具先用原包 `--frames 1 --trace` 錄製視窗試玩，保留完整錄製紀錄，將原始標頭與第一步按位元組另存，交由原包 `--replay` 重播。核對器比對原始場景、重播輸入、模擬摘要、實際步數及擷取幀號。十二次原始錄製的首幀均為第一步，重播也逐張確認為第一步、第一幀。

本機以 Windows 與 WSL2 執行，Linux Vulkan 使用軟體裝置。只有 Windows 兩條試玩路線計入硬體。這些記錄不證明 Tk 介面由 GPU 繪製、乾淨主機安裝成功或已對外發行。

以下兩條指令在保有原包、完整測試記錄及來源快照的工作樹只讀重算。要重新擷取時，依[測量步驟](M20_EDITOR_LAMP.md)指定新的輸出名稱，兩端 `capture` 均加上 `--first-tick-replay`，使用本版索引 SHA-256 `8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975`。

~~~powershell
python -B scripts/m20_editor_lamp.py verify .runtime/m20/headland --sha256 1560519a6abc556718b76d5448231b2e43c423924112aae9d1fa12d0d60735e7
python -B -X utf8 scripts/m20_editor_map.py --build .runtime/m20/headland-build --build-sha256 3bab511ace476ac98a6e0c895c525f5bfec33696bfdf9219eeb42da0061ca02d --current .runtime/m20/headland/lamp-gpu --current-sha256 1560519a6abc556718b76d5448231b2e43c423924112aae9d1fa12d0d60735e7 --previous .runtime/m20/seawall/lamp-gpu-fixed --previous-sha256 88e9ad5183ce97a3c4afa093f821833d4953a60e28720a8664b56903bae5ee40
~~~
