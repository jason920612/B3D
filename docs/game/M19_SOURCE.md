# M19 來源研究與卡點分析

## 獨立重現 M19-A05

在專案根目錄以 Windows x64、MSVC 2022、Windows SDK 和 Python 執行。若已在 x64 開發者終端，可略過第一行。腳本會啟動多個獨立 CLI 程序，驗證工具能跨終端重用。只對腳本內指定的本地研究補丁傳入信任摘要。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
python scripts/m19_source.py
python scripts/m19_source.py --host
python scripts/m19_source.py --matrix
```

工作空間與證據位於輸出中列出的 `.runtime/m19/tmp…` 目錄。每次建立新目錄。`cli.jsonl` 記錄請求及回覆，`report.json` 在驗收完成後保存基準及候選清單、原始檔和 Blender 執行檔及版本鎖前後摘要、故障日誌位置與原生測試輸出。

三種模式都從 `game/src/memory.cpp` 的 `MemoryBudget::stats` 開始。第一次建立候選時插入 `#error M19_EXPECTED_BAD_MEMORY`，要求編譯器在日誌指出檔案及原因。第二次從相同基準另建計畫，改為按現有配置數量預留持有人清單空間。

- 不帶參數時只建置 `modules=["memory"]`。基準和候選均執行原有 `game/tests/memory_test.cpp`，核對共用頁、寫入時複製、暫存資源及並行配額。
- `--host` 另需 CMake 和 Ninja。使用 `assets`、`physics`、`play`、`trial` 四個模組建置無視窗 `b3d-game`，最多兩個並行編譯工作，每計畫預算 1,800 秒及 2 GiB。`game.research.validate` 在 `harbor` 用種子 7 跑燈塔路線，逐 tick 比對基準、候選重播相同輸入和候選自行決策三份狀態。原始紀錄路徑和摘要見 `report.json` 的 `outputs.validation`。

- `--matrix` 使用同一種完整宿主和補丁，改用 [兩世界、三種子試玩](M19_MATRIX.md)。每個配置會執行基準、候選固定輸入及候選閉環三局，總共 18 局。使用已保存的證據時可執行 `python scripts/m19_source.py --check-matrix <工作目錄>`，無須重新編譯。

以上模式均未量測加速幅度，也不授予遊戲切換資格。

## Windows x64 實測紀錄

記憶體核心的基準和候選執行檔摘要不同，均回報 `memory: shared pages, COW, retention, scratch and quota OK`。證據在 `.runtime/m19/tmpual5dq6f/report.json` 和同目錄的 `cli.jsonl`。

完整宿主先前曾在統計 CMake 暫存檔和讀取 Ninja 規則時失敗。磁碟用量統計已略過剛被刪除的檔案。本次重驗另發現 `play/graph` 設定時需要 `tests/test_m10_graph.cpp`，已將它納入唯讀來源。對同一份設定使用 `CREATE_NO_WINDOW` 時，CMake 回傳 0 卻缺少 `CMakeFiles/rules.ninja`。目前由獨立的隱藏 UTF-8 主控台執行建置，不更動呼叫者的字碼頁。

完整宿主證據在 `.runtime/m19/tmptfuhgge0/`。基準及故障版沿用終端的主控台，修正版用獨立的隱藏 UTF-8 主控台。故障版在 `memory.cpp:161` 觸發 C1189。修正版與基準的工具鏈和依賴一致，執行檔摘要不同。`validation-59ab23314058405f9ee216587319334e` 的三局均在 5,207 tick 完成六個檢查點，每局一次獎勵，逐 tick 狀態一致。這次僅執行一個世界及種子，跨領域測試未收齊，研究判定維持 `inconclusive`、`eligible=false`。驗收後另存的 `original-files-after.json` 與基準清單 154 個檔案摘要一致。新版腳本將這項核對併入 `report.json` 的 `original_files_after`。

## 另開終端使用卡點工具

`$ws` 設成已初始化的工作空間。每個規則在同一工作空間和分支下依「名稱@版本」登錄，內容改變要另給版本。

```powershell
.\b3d.cmd game research analyzer register door@1 --min-ticks 8 --workspace $ws --json
.\b3d.cmd game research analyzer list --workspace $ws --json
.\b3d.cmd game research analyzer run door@1 --samples '[{"tick":1,"checkpoint":"door"},{"tick":10,"checkpoint":"door"}]' --workspace $ws --json
```

輸入按 tick 嚴格遞增。連續觀察停在同一檢查點，首末 tick 相差至少 `min_ticks` 時列為卡點。可在登錄時用 `ignore` 排除等待對話等檢查點。分析只反映樣本，沒有補齊觀察空缺。結果帶有工具及輸入摘要，不執行自訂腳本。

## 研究步驟

用 `b3d examples game.research.patch --json` 取得請求格式。每項操作都在呼叫者實際作業系統權限下運行。

1. 以 `game.research.source` 指向 `baseline`，傳入 `paths` 和 `modules`。空路徑陣列列出清單，指定完整相對路徑時回傳 UTF-8 原文及原始位元組 SHA-256。以 `next_cursor` 作為下一頁的 `cursor`。首個基準建置成功後，該分支的 `baseline` 固定到建置副本。不同模組組合請另建工作空間或分支。
2. `game.research.patch` 沿用模組集合與 `source_digest`。每項變更包含 `path`、`action`、`old_digest`。新增使用 `add` 和空值 `null`，替換使用 `replace`，兩者都傳全文 `content`。刪除使用 `delete`。有完整核心的來源樹可在 `game/src` 直屬目錄新增 C++ 檔。已存在的檔案先讀取 `editable`，其中包含選用模組的指定實作和 `game/trial/query.hpp`。建置腳本、第三方、生成物、測試和裁判保持唯讀。
3. `game.research.plan` 綁定 `patch_id`、`source_digest`、`hypothesis`、`suite_id`、`gates` 和 `budget`，可帶 `worlds`、`seeds` 和 `counterexamples`。預設每計畫只建一個候選，建置時間限 900 秒、儲存 1 GiB、試玩 100 局。計畫列出受影響的測試，測試是否已執行以實際報告為準。
4. 檢閱基準及補丁後，僅對已信任內容，在執行 `game.research.build` 的程序設定 `B3D_RESEARCH_TRUSTED_DIGEST` 為 `candidate_source_digest`。以 `research_plan_id` 為目標，支援 `--async`。編譯在 `.runtime/m19/builds` 的新目錄進行。此隔離只分離檔案與產物，沒有提供不受信任程式所需的 OS 沙箱。未提供匹配摘要時回覆 `CAPABILITY_UNAVAILABLE`。編譯失敗查詢 `error.details.log`。
5. 用 `game.research.inspect` 讀取候選 `build_id`，可用 `fields` 篩選 `manifest`、`history`、`channels`、`validations` 及 `missing`。缺件或內容不同時列出原始摘要。建置完成後仍需另外執行 `game.research.validate`。

模組集合 `["trial"]` 僅建置獨立碰撞實驗，`["memory"]` 僅建置記憶體測試，`["core"]` 使用 M6 核心。預設 `["assets","physics","play","trial"]` 走無視窗遊戲宿主建置，需要 CMake 和 Ninja。不同路線的測量不能相互替代。建置記錄使用本機絕對路徑，跨機需按來源及指令另建，直接搬移清單不會搬移執行檔。

## 開發版第一方模組

完整來源樹的[原生清單](../../b3d/m19source.py)列出 10 個模組的 78 個演算法與標頭檔。涵蓋 assets、physics、play、lighting、world、animation、npc、network、advanced 及 effects。可使用的集合取決於來源版本、明列模組和相依模組。例如 NPC 城市邏輯需要 physics 和 play。只列出可修改檔不代表所有模組組合均已完成原生建置。Headland 與更早的編輯器仍使用當版的修改範圍。

模組補丁只限選定來源樹中的既有清單。放進同名目錄的新檔不會自動取得寫入權。需要調整內嵌海島時，沿用[M5 來源重建](M10_ISLAND.md)。研究計畫的 [module_impact](M19_MODULE_IMPACT.md) 保留跨代受影響測項。未涵蓋的模組驗收不得由一般路線、記憶體或碰撞實驗替代。

包含 network 的原生建置會分別記錄 `network_server` 和 `network_client`，其檔案摘要與宿主一起列入 `artifacts`。用 `game.research.inspect` 可發現缺件。CMake 研究建置預設兩個編譯工作，可指定 `B3D_RESEARCH_JOBS=1` 降低負載。

### 用公開 CLI 研究物理批次查詢

[範例](../../scripts/m19_module_query.py)只在 `game/physics/query.cpp` 的結果陣列預留批次容量，不變更射線公式或回傳順序。第一步建立新的工作空間、產生補丁及計畫，並確認缺少建置授權時被拒絕。請選擇尚未存在的工作目錄。

```powershell
python -B scripts/m19_module_query.py .runtime/m19/query1
```

先查閱 `request.json` 中的差異、來源摘要及 `cli.jsonl` 中的研究計畫。確認信任該機器上的來源、建置腳本和候選才執行下一步，將 `$approved` 設為已單獨核准的 `expected`。這個步驟會編譯並實際執行兩份原生程式。

```powershell
$env:B3D_RESEARCH_JOBS = '1'
python -B scripts/m19_module_query.py .runtime/m19/query1 --trusted-digest $approved
```

工具逐一檢查單條和 1,024 條射線的識別碼、排序、命中距離與完整結果摘要，並檢查未涵蓋的 M09-A06 是否阻擋採用。此處只比較查詢行為，不判定效能提升。

[Windows x64 與 Linux x64 實測摘要](M19_MODULE_QUERY.json)記錄同一份 71 檔物理宿主基準與只修改一檔的候選。兩平台各自獨立編譯後，基準與候選執行檔的摘要均有變化。兩種批次的結果摘要分別在四份執行檔間完全相同。兩平台均列出十個未涵蓋驗收項目，`eligible=false`。此結果僅適用於所測的物理查詢。
