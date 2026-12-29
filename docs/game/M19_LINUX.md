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
| `trial` | 基準及候選各執行十輪碰撞查詢，核對獨立裁判的 `wrong_hits` 為零。加速資格另看驗證報告。 |
| `host` | 預設 `assets,physics,play,trial` 啟用 `B3D_RESEARCH_HOST_ONLY=ON`，保留遊戲邏輯、控制器、音訊及試玩，略過 SDL2 圖形播放器。在 `harbor`、種子 7 比對基準、固定輸入重播及閉環候選的逐 tick 狀態、決策與單次獎勵。 |

以上檢查只確認研究能力及測例正確性。完整宿主的單一路線探索不提供發行、效能改善或切換通道資格。
