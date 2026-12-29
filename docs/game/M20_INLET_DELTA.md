# M20-A07　Estuary 升級到 Inlet

兩端共 168 次指令。八組差分更新逐位元組符合原包，全部回退成功。兩端原存檔均可續玩。五處中斷在每端各驗一次，未出現不完整的作用中版本。

這一輪驗證同一份 `gate`、`lamp` 內容在程式更新前後能否維持進度。腳本要求兩版發行識別不同，兩個世界的修訂與內容摘要逐項相等。`coast` 內建修訂另列於索引。跨修訂寫檔與視窗快捷鍵由獨立測試負責。

## 既有證據與缺口

| 項目 | 已有證據 | 本輪如何補足 |
|---|---|---|
| 下載預算、錯簽、中斷 | [線上更新與存檔](M20_UPDATE_SAVE.md) 已驗證舊版升級路線。 [Estuary 差分](M20_ESTUARY_DELTA.md) 驗過錯簽及回退 | 以 Estuary 玩家建立真實舊檔，在本機 HTTPS 中斷 Inlet 下載，重新執行同一請求 |
| 安裝容量、切換與試啟失敗 | [故障復原](M20_FAULT.md) 及 `m20_qa_install.py` 的故障矩陣以 graphics 為起點。[空間試驗](M20_SPACE.md) 另測過 Linux 檔案系統可用量 | 使用本輪差分重組出的玩家包，從 Estuary 完整安裝開始，核對原生預算與交易復原 |
| 存檔保留 | 前輪內容修訂有變，僅切換版本不足以證明原檔可用 | 分別以舊版 `coast`、`gate` 建檔，對照檔案 SHA-256 與續玩結果 |

## 測試邊界

Windows x64 與 WSL2 Ubuntu x64 各有獨立的暫存根。只使用臨時回送倉庫與短期 TUF 簽章。一般安裝及復原由原版 Estuary 安裝器執行，更新器為 `5190ee4c` 既有可攜封裝。下列三組試驗各自建立安裝根，沒有改動正式通道、原始套件或使用者進度。

1. `https` 直接呼叫 `m20_update_save_check.exercise`，執行完整包 HTTPS 下載、錯簽、斷線、重試和離線回退。每次檢查前會關閉服務。玩家從第 300 tick 原檔續玩，另存後才回退。
2. `delta` 重用 `check_m20_headland_delta.exercise`。每個產品從空目錄安裝 Estuary，拒絕錯簽，向本機 HTTP 倉庫請求 Inlet 差分，依 TUF 授權的目標長度與摘要驗證，再對原包逐位元組比對。回退後再檢查兩版清單的世界與檔案。
3. `delta.faults` 直接使用上一組已核對的兩個玩家包與暫存目錄，在另一個安裝根演練切換中斷。只在指定的五次中斷命令使用同輪獨立測試版安裝器。每次重啟原版安裝器核對指標、交易與全部登錄檔案，並從作用中路徑載入 `gate` 原檔。

安裝預算使用 `max_bytes`。故障注入為程序退出，未模擬實體磁碟寫滿或突然斷電。試啟失敗使用既有 `m20_fault.rejected_probe` 合成測試包，其玩家檔不是可執行程式，僅驗證完整性核對後、首次能力探測失敗時的舊版保留。未驗證視窗啟動後的圖形或遊戲崩潰。未核可內容以錯簽時零目標請求、沒有新包快取、舊指標與已驗證的玩家執行檔為證，未進行系統全域程序追蹤。

## 差分實裝

每端 32 次指令。四個產品各自拒絕錯簽且未請求目標，再從正確倉庫各下載一次差分。以下統計更新目標的位元組數，排除首次安裝、索引、TUF 中繼資料、傳輸協定開銷與另案的完整包重試。這些數據只代表本機回送測試。

| 平台 | 產品 | 差分 | 整包 | 減少 |
|---|---|---:|---:|---:|
| windows-x64 | editor | 1,941,325 | 22,164,859 | 91.24% |
| windows-x64 | player | 1,731,902 | 4,084,414 | 57.60% |
| windows-x64 | sdk | 2,683 | 574,836 | 99.53% |
| windows-x64 | server | 2,365 | 2,154,016 | 99.89% |
| windows-x64 | 合計 | 3,678,275 | 28,978,125 | 87.31% |
| linux-x64 | editor | 3,071,826 | 9,492,894 | 67.64% |
| linux-x64 | player | 3,060,406 | 5,977,577 | 48.80% |
| linux-x64 | sdk | 2,696 | 347,784 | 99.22% |
| linux-x64 | server | 2,375 | 2,748,389 | 99.91% |
| linux-x64 | 合計 | 6,137,303 | 18,566,644 | 66.94% |

## HTTPS 完整包與試啟故障

| 平台 | 玩家傳輸所需預算（bytes） | 玩家安裝所需預算（bytes） | 切換前後核對的候選檔案數（含清單） |
|---|---:|---:|---:|
| Windows x64 | 8,168,828 | 10,656,879 | 67 |
| WSL2 Ubuntu x64 | 11,955,154 | 16,560,308 | 65 |

兩端各 20 次 HTTPS 更新、檢查與玩家指令。兩端都以 TLS 1.3 連線。傳輸預算設為 1 byte 時，索引可下載，但玩家包尚未下載即回報 `RESOURCE_EXHAUSTED`。修改已簽署的時間戳記後，回覆 `PERMISSION_DENIED`，沒有目標請求。首次區段只傳送 65,536 bytes 即關閉連線，更新器回覆可重試的 `EXECUTION_FAILED`。重送原請求時重新取得未完成區段。每次失敗、重試成功與回退後，舊檔均能進行到第 5,207 tick，摘要與原檔都保持一致。

原生故障組每端 32 次指令。安裝預算測試各以零、少 1 byte 驗證拒絕，再以恰好足額執行更新。以下為各步驟重啟後的對照。兩端全部相符。日誌與程式摘要見 [本輪結果](M20_INLET_DELTA.json) 的 `result.<platform>.delta.faults.events`。

| 模擬情境 | 最後日誌 | 復原狀態 | 作用中版本 |
|---|---|---|---|
| 兩次預算不足 | `confirmed` | `clean` | Estuary |
| 合成程式試啟失敗 | `verified` | `previous_preserved` | Estuary |
| 複製時中斷，只寫入清單 | `copying` | `previous_preserved` | Estuary |
| 轉新版前中斷 | `probed` | `previous_preserved` | Estuary |
| 轉新版後中斷 | `probed` | `committed` | Inlet |
| 回退前中斷 | `probed` | `previous_preserved` | Inlet |
| 回退後中斷 | `probed` | `committed` | Estuary |

切換後的日誌仍停在 `probed`。安裝指標與同鍵收據已共同指向當次交易，重送時回覆 `replayed`，不會再次更動指標。非提交點的舊檔皆從第 300 tick 前進至第 303 tick。兩個已提交點都到達第 5,207 tick 且結果一致，原檔摘要未變。

## 重現

需要 `.runtime/m20` 的 Estuary 與 Inlet 原始包及索引、Estuary 的 `離線 測試` 目錄、`delta-portable-5190ee4c/archives` 及 `inlet-fault` 的兩端中斷測試工具。兩端 Python 需有更新器測試依賴。從專案根目錄以 PowerShell 執行，每輪改用新的批次名稱。

```powershell
$pin = '4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60'
$win = 'fc4fa2ce7e8f31985e6ba3f2420efe6bda4e838a8bf693befe440b9b59bd8427'
$linux = '22b79f1326296b74b47c151bf3e377d0501e9361fe748d86d60161020056ecdb'
$batch = 'inlet-repeat'
$script = 'scripts/check_m20_inlet_delta.py'
.runtime/m20/tuf-venv/Scripts/python.exe -B $script https --after-pin $pin --batch $batch
.runtime/m20/tuf-venv/Scripts/python.exe -B $script delta --after-pin $pin --batch $batch --fault-pin $win
wsl -d Ubuntu --exec sh -c 'exec "$HOME/.cache/b3d/updater-beacon/bin/python" -B "$@"' sh $script https --after-pin $pin --batch $batch
wsl -d Ubuntu --exec sh -c 'exec "$HOME/.cache/b3d/updater-beacon/bin/python" -B "$@"' sh $script delta --after-pin $pin --batch $batch --fault-pin $linux
.runtime/m20/tuf-venv/Scripts/python.exe -B $script summary --after-pin $pin --batch $batch
```

結果寫入 `.runtime/m20/inlet-delta/`。合併要求兩端使用相同版本索引、腳本及更新器清單。交易識別與指標摘要會因每輪新建的安裝根而改變。請在同一輪內比較。
