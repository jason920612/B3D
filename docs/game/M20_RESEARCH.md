# M19 研究證據如何交給本機發行

在已完成 [M19 驗證](M19.md) 的工作空間和分支，向 [M20 本機封裝](M20_LOCAL.md) 的 `game.release.plan` 提供 `validation_id`。若省略它，繼續使用獨立的本機封裝流程。

```powershell
python -m b3d game release plan coast --workspace $ws --products '["server"]' --platforms '["windows-x64"]' --validation-id $vid --idempotency-key $key --json
```

## 如何判讀

`plan.validation` 和 `game.release.inspect` 的 `index.validation` 記錄相同的研究摘要。查詢索引只讀封裝時的記錄，使用 `game.release.verify` 複驗目前證據。

- `research_eligible` 只適用於 `scope` 和 `suite_id` 指定的測試。碰撞查詢的獨立量測為 `isolated_benchmark`，無視窗記憶體測試為 `headless_memory`。兩者均保留建置、基準、來源、補丁、環境、工具鏈、依賴、測試門檻及原始輸出摘要。
- `bindings` 逐產品與平台比對。僅在無視窗測試的候選執行檔與同平台編輯器封裝中 `.runtime/game/build/b3d-game.exe` 的 SHA-256 完全相符時標記 `editor_host_sha256_match`。它只識別同一個宿主程式，未涵蓋其餘檔案、世界、介面或硬體。
- `unbound` 的原因可能為 `isolated_benchmark`、`different_platform`、`no_editor_host` 或 `different_host`。例如伺服器可附上獨立查詢研究作為參考，仍須自行通過本機封裝校驗。
- `release_qualified` 和 `external_distribution` 均為 false。研究成功不授予執行原生程式、切換 M19 通道、正式發行或散布的權限。

## 複驗與重現

規劃、建置前後、校驗、切換與回退都會核對同分支最新有效的 M19 報告和原始檔案。切換與回退會重開封裝，從實際清單比對宿主，直到交易提交為止持有研究分支鎖。移除必要產物時 `PLAN_EXPIRED` 的 `details.missing` 列出本機路徑及預期 SHA-256。恢復原檔後，若先前複驗失敗，先用新冪等鍵重新校驗。若另有較新的驗證，即使取消或失敗也不能沿用舊報告。

`reproduce` 是可交給同分支 CLI 的重驗操作、目標和參數。以索引中的 `build_id` 和 `research_plan_id` 查閱 `manifest.command` 與 `history`，核對候選並取得信任授權後再執行驗證。新驗證會取代舊資格，請為新的 `validation_id` 重新規劃封裝。

```powershell
python -m b3d game research inspect $buildId --workspace $ws --json
python -m b3d game research validate $buildId --research-plan-id $researchPlanId --workspace $ws --idempotency-key $newKey --json
```

原生建置命令留在本機建置清單，由 `build_command_digest` 核對。發行索引的研究摘要不帶本機路徑、原始追蹤或完整環境。摘要採用 M19 的規範 JSON 編碼，不能單憑公開摘要重建工作空間，仍須保留原始研究資料、建置和工具鏈。此檢查依賴本機紀錄，沒有提供第三方簽章。

## 受控整合測試

`tests.test_m20_research` 預設包含宿主比對測試。要重驗可信候選，另設 `B3D_M20_TEST_CANDIDATE` 為已審查的候選清單檔案、`B3D_RESEARCH_TRUSTED_DIGEST` 為事前核准的來源摘要。可設 `B3D_M20_TEST_BUILD` 指定同平台的伺服器和安裝器目錄。執行 `python -m unittest tests.test_m20_research -v`，測試在暫存工作空間以原生程式產生新報告、建置伺服器包、移走新報告的原始輸出、檢查過期與資料不符，最後恢復並重新校驗。舊報告和原工作空間保持不變。
