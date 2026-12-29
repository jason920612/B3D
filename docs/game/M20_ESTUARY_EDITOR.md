# Estuary 編輯器雙平台多世界驗收

## 實測結果

以凍結來源 `4cc1817` 的 Estuary 發行索引 `f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674` 驗收。[Windows x64 與 Linux x64 比較結果](M20_ESTUARY_EDITOR.json)記錄兩端原包摘要與清單比較。

| 同一任務內的世界 | 每端結果 | 兩端目前清單摘要表 SHA-256 |
| --- | --- | --- |
| 首次編譯 97 份不同來源 | 97 成功 | `ff46fdba6856fcdf2e0637884e02b1b36ff61d47a479fe23a133608e9ee5572a` |
| 更新 97 個世界 | 95 成功，2 保留原清單 | `424e4b7e6d8763147184e7cbf12ec30538856a8be6251c525f277ebb8d71b947` |

兩端在兩批任務後的 97 個世界清單摘要均逐項相同。每批回傳八頁，前七頁各 13 項，最後一頁 6 項。第二批分別對 `coast-093` 回報 `PERMISSION_DENIED`、對 `coast-059` 回報 `MISSING_DEPENDENCY`。每端 97 份舊清單與對應資料塊仍可核對，97 個當前世界均由原生載入器驗證成功，98 份輸入原檔均未改變。

兩端標準地形的松樹高度均為 4.824027000592792 m，低地均為 4.039463261212882 m。兩種配方的世界修訂與分格摘要都逐項一致，重複規劃均命中兩格快取。

## 驗收方法

[驗收腳本](../../scripts/check_m20_estuary_editor.py)先核對受信任的發行索引摘要，再核對本機平台的編輯器封存、內部清單及逐檔內容。每端都在新目錄直接展開原封編輯器，另建工作區。Windows 使用編輯器內附的 Python。Linux 使用本機 Python 3，從編輯器目錄載入隨包交付的 `b3d`。腳本核對實際載入位置、檢查 `game.asset.compile` 自我描述，並在驗收後逐一回比原封編輯器檔案。無需額外研究來源包。

1. 生成 98 份頂點高度不同的 glTF，每份分別透過 CLI 匯入，固定資產與修訂。前 97 份授予發行使用權，最後一份保留未授權。
2. 以一個非同步 `game.asset.compile` 任務編譯 97 個世界，指定 `sources_by_world`、`workers=2`、`release=true` 及 `portable=true`。每世界引用不同來源，目標順序刻意不同於字典排序。
3. 第二個任務對同一批世界平移來源，讓 `coast-093` 改用未授權資產、`coast-059` 改用不存在的修訂。檢查每個世界目前指向的清單，要求其餘世界都更新，失敗的兩個世界仍指向原清單。
4. 兩批都以 `task.get` 每頁 13 項讀回，逐項比對目標順序，並用相同冪等鍵重送。重新核對首批清單及資料塊，再以 `game.asset.verify` 逐一由原生載入器驗證當前版本，確認所有輸入檔內容未變。
5. 同一編輯器的原生宿主另跑[地形插值驗收](M12_INTERPOLATION.md)的新世界案例，比較標準地形與低地的松樹高度、分格摘要、世界修訂及快取命中數。

## 重現

在 Windows 與 Linux 各執行一次，`--output` 分別指定尚未存在的 `windows.json` 和 `linux.json`。將兩份報告放在同一機器後，執行第二行產生比較結果。索引旁須有對應平台原封編輯器。

```text
python -I -B scripts/check_m20_estuary_editor.py --index packages/index.json --sha256 <trusted-index-sha256> --output <platform-report.json>
python -I -B scripts/check_m20_estuary_editor.py --index packages/index.json --sha256 <trusted-index-sha256> --compare windows.json linux.json --output comparison.json
```

比較會逐一核對兩端的世界 ID 和清單摘要。摘要表使用依鍵排序的 UTF-8 JSON，省略分隔空白後計算 SHA-256。這項驗收針對 glTF 編譯、原生載入與地形生成，不涵蓋 Blender 執行、圖形呈現或效能量測。
