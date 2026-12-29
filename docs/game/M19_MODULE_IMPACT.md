# M19 原生模組補丁的影響範圍

[公開 CLI 實測](M19_MODULE_IMPACT.json)使用新的臨時工作區。每次讀取、提出補丁、規劃和嘗試建置均由不同程序執行。測試會清除子程序的候選信任摘要及通道授權，原工作區不受影響。

```powershell
python -B scripts/check_m19_module_impact.py --output module-impact.json
python -B -m unittest tests.test_m19_module_impact
```

## 如何判讀研究計畫

先呼叫 `game.research.source` 選定模組，確認各檔的 `editable`，再以來源及原件摘要呼叫 `game.research.patch`。用該回覆的 `patch_id` 與原本的 `source_digest` 呼叫 `game.research.plan`。詳細用法見[研究流程](M19_SOURCE.md)。

- `required_suites` 是此次計畫指定的試驗。另看 `affected_tests`，其中列出會受影響的驗收編號。這兩欄都不代表測試已執行。
- 修改第一方原生模組時，`module_impact.version` 為 `module_impact_v1`，`modules` 依模組記錄受影響的路徑與相關驗收。每個模組先列出對應里程碑的全部驗收，再附跨模組案例，例如碰撞會影響玩法、連線預測及液體耦合。
- 受影響模組包括祖先候選的修改。驗證會重算檔案清單的差異，與已登記的變更合併，並重新查核[版本化規則](../../b3d/m19_module_impact.py)。計畫版本不符或範圍改變時回覆 `PLAN_EXPIRED`。即使後續補丁只修改核心或還原某個檔案，原先的模組影響仍須查驗。
- 本版的模組驗收尚未全部接入研究裁判，`qualification` 為 `exploration_only`。既有試玩可執行時仍會保留結果。驗證報告列出 `gates.missing_domain_tests`，任何一般測試的成功都不能單獨取得模組資格。未通過的結果仍為 `fail`，缺少領域證據時為 `inconclusive`，兩者均為 `eligible=false`。即使有通道操作授權，這類候選仍不能透過研究驗證切換通道。原本受支援的記憶體和獨立碰撞試驗保留各自的要求。

## 已核對範圍

實際以同一份補丁修改物理求解、任務和連線串流三份演算法來源，各加入一行註解。五個單檔測試分別嘗試修改生成的地圖、規則玩家、CMake、試驗基準和網路傳輸，每次都得到 `PERMISSION_DENIED`。未授權的建置回覆 `CAPABILITY_UNAVAILABLE`，重讀的來源摘要相同。[驗收腳本](../../scripts/check_m19_module_impact.py)沒有啟動編譯器或執行候選。

[七項單元測試](../../tests/test_m19_module_impact.py)另外檢查混合補丁、兩代候選、回復舊內容、循環引用、舊版計畫、實際差異及切換拒絕。最後一項使用模擬的一般路線通過結果，明確檢查實際的驗證報告與通道狀態，不能據此宣稱特定模組的原生測試已完成。
