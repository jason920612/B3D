# Harborlight 原封編輯器回歸

Windows x64 的 CLI、Tk 及 Blender 4.5.18 LTS 各執行 5 個動作，15 次操作均獨立重讀成功。[驗收紀錄](M18_HARBORLIGHT_TRACE.json) 保存發行索引、封包、建置來源及各入口的比對摘要。

| 受測修正 | 實測結果 |
| --- | --- |
| 跨世界提案 | Blender 視口只載入 `lighthouse`。對 `offscreen` 送出門的位置提案後，面板仍可繪製與選取下一個表單。讀取該世界確認提案未改變基準版本。 |
| 玩家移交 | 各工作副本以同版獨立伺服器建立兩個實例，讓玩家離線、移交，再排空。移交識別碼符合本次請求的冪等鍵摘要，兩端記錄及角色歸屬相符。 |
| 連線來源追蹤 | 三份獨立連線都能追溯到各自的加入封包。只修改另一測試副本中一筆來源識別碼後，產品回報 `setup_reference_mismatch`，離線操作不再通過，其他有效移交仍通過。 |

原生啟動器與套件內的 CLI 均列出 126 個動作。相較於[開發版本全目錄驗收](M18_MATRIX.md)，這份原封編輯器未列出 `game.release.*` 的六個發行動作。此處只記錄上述 5 個動作的 Windows 成品回歸，未重跑整份開發目錄。

## 證據與重現

驗收先核對 Windows 編輯器 2,179 個檔案與專服 11 個檔案，再建立逐檔相同的測試副本。編輯器目錄內 12 個 Python 來源檔均符合建置快照。整個測試以套件中的 Python 3.11.9 啟動操作，兩個圖形介面在專用的 Windows 測試桌面執行。專服僅監聽本機回環位址，完成後均已排空。原封目錄與測試副本的檔案樹摘要在驗收前後相同。

在保有原始封包、`離線 測試/windows-x64` 展開目錄與對應 `harborlight-build` 建置來源的環境中，以新目錄重現。Blender 可用 `--blender` 指定。

```powershell
python -B -X utf8 scripts/m18_set_harbor.py .runtime/m20/harborlight .runtime/m18/hl-new
```

完整工作副本、連線紀錄與視窗輸出保留在私人測試目錄，彙整結果位於 `hl-new/harborlight.json`。
