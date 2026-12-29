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

## M19-A08 實測的 Windows 編輯器研究包

使用 `headless_memory` 的合格報告，在同一分支建立獨立的本機研究包。先驗證 Breakwater 的 Windows 編輯器 ZIP，再將產品檔複製至新目錄。以原宿主規劃時，結果為 `unbound / different_host`。改用候選執行檔和對應建置設定後重新規劃、封裝、校驗並重開 ZIP，結果為 `editor_host_sha256_match`。排除說明與封裝產生的中繼資料後，只有宿主檔案的摘要改變。

| 證據 | 實測值 |
| --- | --- |
| M19 驗證 | `validation-251a68235b5a44eaaf9e8ff5f2b395f9` |
| Breakwater 對照發行組 | `0816f1cf73d906201f0101b6bfb90083d90dbf819adab253546630b16a751147` |
| 研究發行組 | `82206447dd4a634a985918b2a623b385a02104748f7cf3428c8b8e66dd244b8e` |
| 研究 ZIP SHA-256 | `cd5ac2088be0d68110593e9587ed28f3eca8b56593c73dfdc78efd7da11ce564` |
| ZIP 內宿主 SHA-256 | `19f58e1419fb38e36f35c0e39179d4a270359376992f57a740d03b2e6f4e879b` |
| 本機 report.json SHA-256 | `08d810346bba84970666d59da5ffaf19ef54f9a5f99ab8b7d8a4d232df95ed88` |

只把核准過的宿主從研究 ZIP 解出，透過原生介面執行 `lighthouse_layout_v1`。種子 7 在 harbor 和 orchard 各於 5,200、5,263 tick 完成返航。此宿主只含 assets、physics、play、trial，呼叫 `game.render.trace` 回傳 `INVALID_ARGUMENT` 和 `Unknown operation`。研究包沒有通過完整圖形編輯器驗收。69 份 M19 JSON 前後摘要一致，沒有啟用 M20 通道或授予散布權。研究 ZIP 與原始輸出僅保存在本機。

### 在另一組已核准的本機輸入重跑

使用已驗證的 Windows 編輯器發行索引與預先固定的 `release_id`。請先獨立審查研究來源和執行檔，將已信任的來源摘要設於 `B3D_RESEARCH_TRUSTED_DIGEST`，將核准的執行檔摘要傳給 `--host-sha256`。腳本會執行此宿主。指定尚不存在的輸出目錄，工作空間須保留 M19 同分支最新報告。此命令新增本機規劃、封裝和校驗記錄，不切換通道。

```powershell
python -B scripts/m20_research_editor.py --workspace $ws --validation-id $vid --host-sha256 $hostSha256 --index $indexPath --release-id $releaseId --output $newFolder
```

輸出含 `report.json`、兩個世界的逐步結果及 `unsupported.json`。輸入目錄、工作空間和驗證記錄的識別碼會影響計畫摘要，重跑時應核對宿主及測試結果，發行組識別碼可能不同。

## 穩定通道加入後的交接回歸

[交接測試](../../tests/test_m20_research.py)兩項均通過，含實際執行的 `test_real_handoff`。本次採用 [M19_FULL](M19_FULL.json) 的 Windows 記憶體測量候選，來源摘要開頭為 `7631b067`，宿主摘要開頭為 `19f58e14`。基準與候選各核對 175 份來源與 7 份產物。原研究目錄 69 份 JSON 的前後內容相同。

測試在暫存工作空間規劃及封裝專服。原始證據遺失、驗證被取代和報告不一致都會阻擋切換。只有重新通過核對的測試組在該目錄記錄了第一代 preview。此測試驗證研究證據交接，沒有把研究宿主裝進專服，沒有批准採用候選，也沒有切換實際通道。
