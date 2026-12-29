# B3D 0.5.0 · Windows x64 交付紀錄

[開發計畫](ROADMAP.md) 的 M1 至 M5 已在本機代表情境通過。詳見 [P01 至 P13 證據](M5_TRACE.md) 與 [驗收範圍](PROGRESS.md)。以下是最後封裝完成後的紀錄，測試工作空間未打進 ZIP。

## 成品

| 版本 | 位置 | 位元組 | SHA-256 |
|---|---|---:|---|
| 完整 | [full](../dist/B3D-0.5.0-windows-x64-full.zip) | 504,539,954 | `c7357a4b6cb0613979cd2aecf5e47832058cd8b24ea463d369294f822569b57e` |
| 精簡 | [core](../dist/B3D-0.5.0-windows-x64-core.zip) | 12,451,805 | `7fc9fda127b502eda1472a3b695a151552db91985d1bc0046237c77d87262801` |

- [可攜版](../dist/B3D/) 已從 full 解壓。執行 b3d.exe 即可使用，無須安裝或修改系統 PATH。
- [安裝器](../dist/setup.exe) 可用於另行安裝、回退及移除。兩個 ZIP 均在同目錄時優先選 full，精簡版請明確指定 -Package。[安裝指南](M5_INSTALL.md)
- [快速開始](M5_START.md) 的燈塔範例已由解壓後的完整套件執行，讀取套件自身 Python 3.11.9、Blender 4.5.18，逐項校驗 5,671 個檔案，成果含 38 個物件。

## 最終驗收

1. 啟用 B3D_TEST_BLENDER、B3D_TEST_EXTENSION 與 B3D_TEST_COMPILER。python -m unittest discover -s tests 執行 228 項全部通過。
2. [正式包驗收](../demo/m5/release/final-vsrc1egf/report.json) 確認兩個 ZIP 的 SHA-256，實際安裝至含中文和空格的目錄，PATH 限制為 Windows System32。將原工作空間改名後，兩個版本均能還原同一封裝。遷移至 4.5.17 並切回 4.5.18 後，Parcel 身分與各軸 1.86 公尺保持一致。
3. [GUI 驗收](../demo/m5/gui/verified/report.json) 以與正式套件清單相符的兩個發行目錄執行。真實 Blender 視窗以程式操作，房屋高度增加 35%，重開後數值一致。
4. [中斷恢復](../demo/m5/recovery/report.json)、[相容性遷移](../demo/m5/migration/run-s3se982e/report.json)、[版本切換](../demo/m5/engines/report.json)、[自訂世界工具](../demo/m5/tools/validated/report.json) 分別保存實機證據。

本次驗收在一台 Windows 電腦進行。沒有在第二台實體主機驗收，也沒有對外上架。完整包含官方 Blender 對應來源和授權資料，公開再散布前仍需檢查相依元件的來源及授權。參見[元件與來源](M5_NOTICES.md)。
