# Causeway 升級到 Estuary 的差分與進度相容性

**兩版進度請分開存檔。** 升級和回退本身保留舊進度，玩家也會按存檔中的世界版本續玩。但同名世界開新局時，若明確指定舊版存檔路徑，原版 Estuary 允許覆寫。此項以舊檔複本驗證，詳見 `duplicate_destination`。本輪未測預設快捷存檔路徑。

範圍為 Windows x64 與 Ubuntu WSL2 x64 的本機實裝。每個產品使用獨立暫存目錄、Causeway 的原版安裝器及 `5190ee4c` 可攜更新器。測試只在回送位址供應臨時 TUF 倉庫，沒有更新正式通道。世界內容以無視窗玩家測試，不含圖像或效能評量。

## 安裝及回退

各產品從空目錄安裝 Causeway。先檢查錯誤簽章遭拒、沒有下載目標且安裝狀態不變，再使用原包摘要請求 Estuary 差分。核對服務端請求、TUF 授權的整包長度與 SHA-256，並逐位元組比對重組結果和原始發行包。最後以安裝器回退，檢查作用中版本與執行檔摘要恢復，兩版仍通過驗證，且兩版世界清單符合各自索引。

數據只計算更新時的差分目標與相對應的完整壓縮包大小，單位為 bytes。排除首次安裝、TUF 中繼資料、索引及傳輸協定開銷。

兩端各執行 58 次指令。八組錯簽均回傳 `PERMISSION_DENIED` 且目標請求數為零，正常更新均只取用一個差分目標，整包比對及回退全部通過。

| 平台 | 產品 | 差分 | 整包 | 減少 |
|---|---|---:|---:|---:|
| windows-x64 | editor | 4,883,857 | 22,163,868 | 77.96% |
| windows-x64 | player | 1,768,897 | 4,083,430 | 56.68% |
| windows-x64 | sdk | 2,688 | 574,843 | 99.53% |
| windows-x64 | server | 1,764,097 | 2,154,016 | 18.10% |
| windows-x64 | 合計 | 8,419,539 | 28,976,157 | 70.94% |
| linux-x64 | editor | 8,720,383 | 9,492,132 | 8.13% |
| linux-x64 | player | 5,526,623 | 5,976,339 | 7.52% |
| linux-x64 | sdk | 2,692 | 347,782 | 99.23% |
| linux-x64 | server | 2,470,105 | 2,748,390 | 10.13% |
| linux-x64 | 合計 | 16,719,803 | 18,564,643 | 9.94% |

## 世界版本與進度

每端先用已安裝的 Causeway 選取 `gate`、`lamp`，分別在第 1,400 tick 存檔，另從頭錄製完整的 5,207 tick 輸入軌跡。更新後讀取舊檔、另存、重播及建立新局。回退後再次讀取舊檔，也讀取新局存檔並推進 3 tick。比較各步的世界名稱、版本、內容摘要和最終模擬摘要，並在回退後重算所有原始檔及另存檔摘要。

錯綁測試只操作一次性副本。存檔以真實新版世界版本取代舊版標記，同時重算外層校驗，保留原始世界內容。重播只換初始狀態的版本標記。另一份新安裝副本只將清單中的版本改回舊版，保留新內容和檔案摘要。另測試在讀檔與重播時強制指定同名世界。

兩端兩個世界均保留原版識別與進度。原版結局、新版續玩、新版重播與回退後再次續玩的模擬摘要按世界一致。新版開局記錄的世界版本來自新索引，回退後以舊版玩家載入新進度仍保留新版本，推進至第 1,403 tick。所有另存的進度與原始軌跡均未被更新器或安裝器修改。

| 錯綁或衝突 | 兩平台的拒絕結果 |
|---|---|
| 存檔只換世界版本且重算校驗 | `INTEGRITY_ERROR` |
| 套件清單版本與世界檔不符 | `INTEGRITY_ERROR` |
| 重播初始世界版本與內容不符 | `REPLAY_DIVERGED` |
| `--world` 同時指定 `--load` 或 `--replay` | `INVALID_ARGUMENT` |

## 重現

需要兩版原始套件及索引、Causeway 的 `離線 測試` 目錄、原封 `delta-portable-5190ee4c/archives`，以及已安裝專案更新依賴的 Python。從專案根目錄執行，兩端須共用同一 `.runtime/m20`。重跑時用全新的批次名稱。

```powershell
$pin = 'f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674'
$batch = 'estuary-repeat'
$script = 'scripts/check_m20_estuary_delta.py'
.runtime/m20/tuf-venv/Scripts/python.exe -B $script --after-pin $pin --batch $batch
wsl -d Ubuntu --exec sh -c 'exec "$HOME/.cache/b3d/updater-beacon/bin/python" -B "$@"' sh $script --after-pin $pin --batch $batch
.runtime/m20/tuf-venv/Scripts/python.exe -B $script --after-pin $pin --batch $batch --summarize
```

兩平台原始記錄與合併結果寫入 `.runtime/m20/estuary-delta/`。報告含原始記錄摘要，執行時間等觀測值會隨環境而變動。合併只接受同腳本摘要、同一對索引及兩平台各四個產品的完整批次。參見 [本輪結果](M20_ESTUARY_DELTA.json)。
