# Inlet 原封編輯器多世界驗收

使用 `103cc69` 的 Windows x64 和 Linux x64 編輯器，在各自的新目錄中依[既有批次驗收程序](../../scripts/check_m20_estuary_editor.py)執行。發行索引 SHA-256 為 `4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60`。兩端均核對封存、內部清單與 CLI 的載入位置。Windows 使用包內 Python，Linux 使用系統 Python 載入包內 `b3d`。本項不需要 [M19 研究套件](M19_INLET.md)。

## 結果

[雙平台報告](M20_INLET_EDITOR.json)中的兩批清單均逐世界比對。Windows 和 Linux 的結果彼此相同，每端亦與 [Estuary](M20_ESTUARY_EDITOR.md) 對應的 97 個世界逐項相同。

| 任務 | 每端結果 | 世界 ID 對應清單摘要表的 SHA-256 |
| --- | --- | --- |
| 一次編譯 97 份不同 glTF 來源 | 97 成功 | `ff46fdba6856fcdf2e0637884e02b1b36ff61d47a479fe23a133608e9ee5572a` |
| 同批世界平移與兩種失敗情境 | 95 更新，2 保留原版本 | `424e4b7e6d8763147184e7cbf12ec30538856a8be6251c525f277ebb8d71b947` |

- 每批使用兩個工作執行緒，透過 `task.get` 取回八頁，順序與請求一致。以同一冪等鍵重送，均取得原任務。
- 第二批的 `coast-093` 缺少發行使用權，回報 `PERMISSION_DENIED`。`coast-059` 的來源修訂不存在，回報 `MISSING_DEPENDENCY`。這兩個世界仍指向舊清單。每端 97 份首批清單和引用資料塊仍可核對，97 個目前版本均由原生載入器驗證成功，98 份輸入原檔未改動。
- 兩端的標準地形松樹高度均為 4.824027000592792 m，低地為 4.039463261212882 m。兩種地形的世界修訂、分格摘要及快取命中數與 Estuary 相同。

## 重現

先在各平台執行第一行，分別輸出 `windows.json` 和 `linux.json`。再將兩份報告置於同一台機器執行第二行。比較不同發行版本時，另外逐項比對各平台報告的 `result.published`、`result.updated` 及 `result.terrain`。本項驗證可攜資產與地形生成，未檢查遊戲存檔的格式相容性。

```text
python -I -B scripts/check_m20_estuary_editor.py --index packages/index.json --sha256 <trusted-index-sha256> --output <platform-report.json>
python -I -B scripts/check_m20_estuary_editor.py --index packages/index.json --sha256 <trusted-index-sha256> --compare windows.json linux.json --output comparison.json
```
