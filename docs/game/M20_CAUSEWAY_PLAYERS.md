# Causeway 首輪八包玩家驗收

本機候選為 `b9b07bbf5993c8562b40c2c5a974555465e613c74bce363b15516a448e8e4df1`，索引 SHA-256 為 `551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727`。八包及前版 Headland 兩包玩家已核對檔案、清單和世界內容。新包的玩家及編輯器各含兩份 M8 場景，伺服器及 SDK 只帶世界清單。驗收直接解開候選，沒有重編 M8、執行安裝器或改寫發行包。

| 回放來源 | 每方向步數 | 雙向逐步檢查 |
|---|---:|---|
| Headland 海岸 | 5,207 | 通過 |
| Causeway 內建海岸 | 5,207 | 通過，且與 Headland 海岸一致 |
| Causeway 倉庫燈籠 | 5,207 | 通過 |
| Causeway 鏤空塔門 | 5,207 | 通過 |
| Causeway 雨天碼頭 | 5,602 | 通過 |

Windows x64 與 Ubuntu WSL2 的 Linux x64 玩家在各自獨立的本機檔案系統記錄，再交叉重播對方的軌跡。每個方向各 26,430 步，兩方向共 52,860 步。每段都完成任務、領取一次獎勵並返回。每種內容的有序玩法摘要與最終摘要一致，原始軌跡包含不同的工作階段識別。

另交換前版海岸和三個新版世界的存檔，各方向前版均從 1,100 步繼續至 1,103 步，新版均從第 3 步繼續至第 6 步，舊檔保留。Windows 另以隱藏軟體視窗及隔離的預設路徑按 F9 讀回 Headland 第 1,100 步，再按 F5 儲存至第 1,105 步。Linux 測試涵蓋 CLI 存讀及回放，未測實體鍵盤。此次未量測 GPU。

[完整證據](M20_CAUSEWAY_PLAYERS.json) 的 SHA-256 為 `3e67df7f18a55ea38da4a3149723d6b3aed15339e58c4c9c8c8561d39b3d2222`。

## 重驗

在 Windows、Linux 各建一個私人測試目錄。將核對過的兩版玩家各自解壓至其中的 `headland` 和 `causeway`。使用 Python 3.11 以上，保持預設的斷言檢查。以下在各端的倉庫根目錄執行，將角括號換成本機絕對路徑。

```text
python -B scripts/check_m20_causeway.py --previous <本端>/headland --current <本端>/causeway --work <本端>/record
python -B scripts/check_m20_causeway_cross.py <本端> <另一端的record副本>
```

兩端都完成第一步後，互換 `record` 目錄的完整副本，再執行第二步。重驗只使用本機可信的原版玩家和本次產生的測試存檔。在 `cross/cross.json` 讀取結果。每次使用新目錄，保留舊紀錄。
