# M19 完整宿主的記憶體研究驗證

這個流程要回答一個具體問題。改寫 `MemoryBudget::stats()` 後，燈塔任務和失敗反例是否仍可重現，單世界和雙世界的查詢延遲能否同時改善，並且守住各自的記憶體上限？

## 可重建的 CLI 流程

在具備 MSVC、Windows SDK、CMake、Ninja 的 Windows x64 開發環境，從專案根目錄執行。範例僅對剛產生的測試補丁傳入信任摘要。原生程式可使用呼叫者的本機權限，只適用已審查的本地來源。每次 `prepare` 都建立獨立工作空間與分支資料。各階段會保存請求、回覆與判定依據。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
python -B scripts/m19_full.py prepare
$work = '<上一步輸出的 full-… 目錄>'
python -B scripts/m19_full.py limited $work
python -B scripts/m19_full.py rejected $work
python -B scripts/m19_full.py validate $work
# 僅在 validate 回報合格後
python -B scripts/m19_full.py switch $work
python -B scripts/m19_full.py rollback $work
python -B scripts/m19_full_evidence.py $work
```

- `prepare` 由 `game.research.source` 讀取基準，只在補丁內預留持有人清單容量並直接建構各項。基準和候選各在新工作樹建置 `b3d-game`、`memory_test`、`m19_memory_probe`，三者都連結該版本的 `b3d_core`。先確認未授權的建置請求被拒。
- `limited` 沿用既有基準與補丁，在另一計畫中只給一局預算，應得到 `inconclusive` 和 `case_budget`，且無法採用。
- `rejected` 在另一個候選故意遺漏持有人名稱。原生測試應回報錯誤，判為 `fail`，停止後續計時並拒絕採用。
- `validate` 使用 `game.research.validate` 重新量測。只有 `verdict=pass` 且 `eligible=true` 才能繼續。未達標保留實測值和拒絕原因。
- `switch` 先鎖定既有試玩，在測試工作區驗證缺權與暫缺原始證據都會遭拒，再切換 `preview`。前後各開兩個世界，每世界三局。另鎖定一批候選局留待回退後開始。
- `rollback` 確認回退後新計畫回到基準，預先鎖定的候選局仍跑候選，舊局證據摘要維持原值，配對無狀態分歧。此腳本不切換穩定通道。

## 自行呼叫研究命令

以 `assets,physics,play,trial` 四模組的無視窗宿主為限。只接受 `game/src/memory.cpp` 的 `MemoryBudget::stats()` 在既有鎖內組裝查詢結果的修改。此檢查比對文字邊界，仍須事先審查及信任原生補丁。在 [來源研究](M19_SOURCE.md)取得補丁後，把以下欄位和 `source_digest`、`patch_id`、`hypothesis` 一起傳給 `game.research.plan`。

```json
{
  "suite_id": "lighthouse_layout_v1",
  "worlds": ["harbor", "orchard"],
  "seeds": [7, 11, 19],
  "counterexamples": ["lighthouse_rain_blocked_v1"],
  "gates": {"profile": "memory_stats_v1", "pairs": 10},
  "budget": {
    "max_cases": 100, "max_instances": 2, "max_ticks_per_case": 36000,
    "max_wall_seconds": 1800, "max_storage_bytes": 2147483648, "max_candidates": 1
  }
}
```

計畫回傳 `validation_profile`。十對測量最少需 76 個案例，包含 24 局路線、12 個反例及 40 個程序。每增加一對再加四個案例。更改驗收條件、加入未涵蓋的檔案、缺少研究執行檔或未達最小預算均無法取得資格。歷史 [六組探索矩陣](M19_MATRIX.md) 維持原判定。

## 判據與限制

1. 原有六組之外，固定保留 `harbor/41` 和 `orchard/44` 兩組不同門位置。每組各開基準、候選固定輸入、候選自行決策三局。按世界與模式列出到達時間、成功數、失敗原因及六個有序事件的覆蓋。所有局都必須領取一次獎勵並返港，八組要有八條不同位置軌跡、兩種天氣及正確接觸距離。逐步核對狀態、觀察、事件、輸入和檢查點。
2. 兩版都執行共享頁、寫入時複製、暫存與額度測試。另在同一批實例中驗證 32 MiB 的工作成功推進 60 步，超額 1 byte 的工作無進度，最後資源釋放。雨天封門案例驗證原局、固定動作重播、前 119 步縮減與移除首個移動後第 3 步的位置分歧。
3. 正確性通過後，單帳本、雙執行緒獨立帳本分別以 A/B、B/A 交錯啟動新程序。每帳本預熱 96 次、穩態 384 次。計時僅包住 `stats()`，穩態吞吐量另計入暫存配置與觀察。每次觀察的欄位摘要都與 Python 獨立重算的預期值核對。記錄程序啟動至進入主程式的時間、延遲分布、雙執行緒重疊時段和作業系統回報的程序記憶體峰值。未強制清空作業系統快取。
4. 兩組各自依 [M19 的門檻](M19.md) 判定。以獨立程序對的 p95 比值取中位數，用種子 1906 重抽 10,000 次，經驗區間上界必須小於 0.95，每對峰值比不得超過 1.05。任何錯誤觀察均淘汰。沒有足夠樣本、區間跨門檻、缺少並行重疊或有效峰值時不授權。

`scope=headless_memory` 只涵蓋上述工作量。效能數字指帳本查詢，不代表整局幀率、影像、網路、任意世界、其他引擎變更或 M20 發行已通過。佇列租約撤銷、完整封裝、跨機重建與正式發行要另外驗收。驗證在分支目錄保存 `raw-<validation_id>.json`，報告綁定原始摘要、工具鏈、建置命令、來源、測試程式、分析程式、計畫、平台與最新資格。既有建置即使後來工作目錄有變更，仍以該建置保存的完整來源為準。

## Windows x64 本機量測

本次 [實測摘要](M19_FULL.json) 的基準來源摘要以 `bcfbf78a` 開頭，統計查詢修改後的候選以 `7631b067` 開頭。兩版均由獨立工作樹重編。下表是每對程序的候選／基準比值，越小代表查詢時間越短或程序峰值越低。

| 帳本工作量 | 獨立程序對 | p95 比值中位數 | 95% 經驗區間 | 峰值比最大值 |
| --- | ---: | ---: | --- | ---: |
| 單世界 | 10 | 0.2815 | 0.2277 至 0.4249 | 0.9570 |
| 雙世界 | 10 | 0.2808 | 0.2001 至 0.3207 | 0.9115 |

28,800 筆查詢（含暖機）均符合獨立計算值，24 局燈塔試玩和 12 個跨域案例均通過。只有正常候選獲得資格。單局預算候選停在 `inconclusive / case_budget`，省略持有人名稱的候選停在 `fail / memory_test`，兩者均在量測效能前被攔下，預覽切換均回 `PLAN_EXPIRED`。

演練曾暫移測試工作區的原始證據，採用時正確列出缺件摘要並拒絕。復原檔案後成功切換預覽並回退。切換前已鎖定的基準局、回退前已鎖定的候選局都依原版本完成，六組配對無狀態差異。未獲授權的切換與回退均回 `PERMISSION_DENIED`。

以上數字只對應當次封存的來源。隔離工作樹的來源與產物摘要全部吻合。同期主工作樹的 `game/play/main.cpp` 加入圖形播放器讀回功能。該檔只供 `b3d-island` 使用，沒有連結至上表所用的三個執行檔。這份紀錄不替其他來源快照背書。
