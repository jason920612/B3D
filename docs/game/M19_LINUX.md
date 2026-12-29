# M19 Linux 原生研究與重編

在 Linux 或 WSL2 的 Linux 終端進入已檢閱的可寫來源工作樹。建議在 Linux 原生檔案系統建立私人目錄，確保工作樹可執行原生檔案、建立 SQLite 鎖及保留 POSIX 權限。請保留原始遊戲與編輯器，為研究另開工作空間。

## 環境

- 平台為 Linux x86-64、glibc、Python 3.11 以上，動態載入器為 `/lib64/ld-linux-x86-64.so.2`。需要 `/proc` 辨識同一建置工作階段內的編譯程序群組。WSL 使用發行版內的 Python。
- 所有模式都需要支援 C++23 的 `clang++`、C++ 標準函式庫開發檔及 `ld`。完整宿主另需 CMake 3.25 以上、Ninja、`ar`、`ranlib` 和 OpenSSL 3 開發檔。工具從系統預設路徑尋找，在 Ubuntu 為 `/bin:/usr/bin`。工作樹不會自動安裝套件。
- 完整宿主需包含 `game/linux`、`game/tests/memory_test.cpp`、`tests/test_m10_graph.cpp` 與完整模組來源。請一併保留共用來源清單中的 `scripts/build_m6.ps1` 與 `scripts/build_game.ps1`。Linux 編譯過程直接調用 Clang 和 CMake。

## 信任與預算

任一 CLI 呼叫端均可透過 `python3 -m b3d execute --stdin --json` 使用 [M19 研究操作](M19_SOURCE.md)。先以 `game.research.source` 讀取基準，再以 `patch` 及 `plan` 確認檔案差異、舊摘要、模組、預算和 `candidate_source_digest`。對每個模組集合使用獨立工作空間，同一個基準會固定模組集合。

原生編譯和執行沿用目前使用者權限，無不受信任程式碼沙箱。請先核對基準、候選與工具鏈，再對單次 `game.research.build` 或 `game.research.validate` 請求提供已批准的完整摘要。以下 `build.json` 與 `validate.json` 分別以研究計畫 ID 和候選建置 ID 作為目標。

```sh
python3 -m b3d schema game.research.build --json
B3D_RESEARCH_TRUSTED_DIGEST="$approved" python3 -m b3d execute --stdin --json < build.json
B3D_RESEARCH_TRUSTED_DIGEST="$approved" python3 -m b3d execute --stdin --json < validate.json
```

授權缺失或摘要不符時，建置回覆 `CAPABILITY_UNAVAILABLE`。每次嘗試在 `.runtime/m19/builds` 產生新目錄。第一次建置的基準和候選共用計畫時間與儲存預算。CMake 每次最多執行兩個平行工作，獨立測例依序編譯。建置程序約每 250 毫秒檢查預算，超限時停止程序群組並回覆 `RESOURCE_EXHAUSTED`。磁碟檢查採取樣方式，短暫用量可能超過門檻。失敗時保留 `details.log` 指向的診斷紀錄。

編譯採固定環境，省略呼叫端的旗標、預載設定及授權值。建置紀錄保存命令陣列、工具路徑與 SHA-256、來源摘要、系統標頭、載入器列出的動態函式庫和產物。完整宿主另追蹤三個計數器外掛、記憶體測試及量測程式。可用 `game.research.inspect` 核對 `missing`，並比對基準與候選的 `toolchain_digest` 和 `dependencies`。環境不同時須在一致環境重建，不能據此判定效能改進。

## 重現驗收

以下腳本會自行批准已檢閱來源上的指定測例補丁。請只在信任整份來源及本機工具鏈時執行。每個模式先驗證未授權拒絕、刻意的 `#error M19_EXPECTED_FAILURE`、同計畫重試超限，再用新計畫修正、重編及執行。每計畫預算 1,800 秒、2 GiB，預設每計畫只允許一次建置嘗試。

```sh
python3 -m unittest discover -s tests -p test_m19_linux.py
python3 scripts/m19_linux.py --profile memory
python3 scripts/m19_linux.py --profile trial
python3 scripts/m19_linux.py --profile host
```

省略 `--profile` 會依序執行三種模式。每次在 `.runtime/m19/linux-…` 建立工作空間，保存各模式的 `.jsonl` 請求回覆與 `.json` 驗收摘要。

| 模式 | 可觀察結果 |
| --- | --- |
| `memory` | 基準及候選獨立執行 `memory_test`，共用頁、寫入時複製、保留、暫存與配額檢查輸出相同。 |
| `trial` | 候選在有序牆面中搜尋掃掠區段，基準及候選各執行十輪碰撞查詢，核對獨立裁判的 `wrong_hits` 為零。加速資格另看驗證報告。 |
| `host` | 預設 `assets,physics,play,trial` 啟用 `B3D_RESEARCH_HOST_ONLY=ON`，保留遊戲邏輯、控制器、音訊及試玩，略過 SDL2 圖形播放器。在 `harbor`、種子 7 比對基準、固定輸入重播及閉環候選的逐 tick 狀態、決策與單次獎勵。 |

以上檢查只確認研究能力及測例正確性。完整宿主的單一路線探索不提供發行、效能改善或切換通道資格。

## WSL2 實測

Ubuntu x86-64 使用 Clang 21.1.8、CMake 4.2.3 和 Ninja。三種模式都在獨立工作空間通過未授權拒絕、預期編譯失敗、超過次數拒絕、修正後重編及實際執行。四個單元測試另涵蓋平台限制、宿主目標、建置前配額和獨立程序群組停止。

記憶體核心的兩個執行檔皆印出 `memory: shared pages, COW, retention, scratch and quota OK`。完整宿主的三局各執行 5,207 ticks，狀態與決策相同，各取得一次獎勵。驗證結果為 `inconclusive`、`eligible=false`，保留原通道。

首個碰撞補丁只在掃掠全程位於首堵牆前方時提早返回，其餘查詢仍掃描全部牆面。十對測量都無碰撞判錯，但候選與基準的 p95 比值中位數為 1.076，95% 區間為 [1.040, 1.121]，未達上界低於 0.95 的要求。驗證回覆 `fail`、`eligible=false`。可用 `python3 scripts/m19_linux.py --profile trial-early` 另行重現此補丁，預設三模式不包含這個對照實驗。

第二個補丁改以 `std::lower_bound` 找出可能相交的第一堵牆，再檢查掃掠範圍內的牆面。十對測量仍是零判錯，p95 比值中位數為 0.07065，95% 區間為 [0.06908, 0.07202]，峰值記憶體比值最高為 1.00384。此獨立查詢測例回覆 `pass`、`eligible=true`。效能結論僅適用於本機與該有序牆面資料集，沒有修改遊戲的原始碰撞程式或切換通道。

[實測摘要](M19_LINUX.json) 保存來源、工具、系統相依檔、執行檔及證據的 SHA-256。此次本機證據副本位於 `.runtime/m19/linux-PxSTPqwH/{memory,trial-early,trial,host}/`，包含 CLI 請求回覆、編譯日誌和可用的原始驗證報告。首個碰撞實驗原先以 `trial` 名稱執行，歸檔時另標為 `trial-early`，保留原始日誌。
