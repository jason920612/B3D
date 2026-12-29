# M20-A07　有存檔時的線上更新失敗與復原

Windows 10.0.26200 和 WSL2 Linux 6.18.33.1 各執行 15 筆命令。先以封裝內的獨立更新器安裝 graphics 玩家，再用已安裝的玩家在無視窗模式推進到第 300 步，保存 `island.save.1`。玩家當時已取得保險絲，任務階段為 `equipped`。這份原檔存放於安裝根和更新快取之外，每次續玩都直接讀取原檔。

每次更新呼叫都使用同一安裝根、私人快取、信任根及本機 HTTPS 網址。更新器結束後，腳本關閉該網址的監聽 socket，再執行 `game.install.inspect` 核對目前版本、清單摘要、所有版本的檔案驗證及交易復原狀態。接著從指標指定的實際安裝目錄執行 `b3d-player --headless --load <原檔>`。測試使用短期 TUF 簽章和臨時 CA，只有更新器子程序收到 `SSL_CERT_FILE`，所有實際請求均使用 TLS 1.3。

## 結果

| 輸入 | Windows 與 Linux 實測 | 關閉服務後的結果 |
|---|---|---|
| `--max-bytes 1` | `RESOURCE_EXHAUSTED`，封裝下載前即拒絕。Windows 需要 6,959,314 位元組的傳輸預算，Linux 需要 7,932,856 位元組 | graphics 讀原檔通關 |
| 已簽署的 timestamp 內容被改動 | `PERMISSION_DENIED`，原因為 `UnsignedMetadataError`，沒有請求 targets 下的檔案 | graphics 讀原檔通關 |
| 玩家下載途中關閉連線 | 服務先回應 206 和原定長度，只送出 65,536 位元組。更新器實收同樣長度，回傳可重試的 `EXECUTION_FAILED` | graphics 讀原檔通關 |
| 原命令原鍵重試 | 兩端均成功安裝 Beacon，保留已驗證的 graphics。玩家包僅有一塊，須重新下載完整區塊，Windows 3,479,657 位元組，Linux 3,966,428 位元組 | Beacon 直接讀第一版原檔通關 |

三次失敗後，安裝指標 `.b3d-install/state.json`、現行玩家執行檔和原始存檔均維持初始 SHA-256。成功重試才切換指標及玩家版本，存檔仍未改動。兩平台共八次離線續玩都在第 5,207 步完成任務並返港，終態摘要為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。

| 本次證據 | Windows | Linux |
|---|---|---|
| 初始指標 SHA-256 | `62662484831fa94f1e0cfe8840f0e395f6f453801b2d745e4f56332acf7f8511` | `36071d3de16c57817f26b6565969a765e51c150ea87c243faae3f36b26263ba0` |
| 原始存檔 SHA-256 | `3811fbfb24ff99a1152cac1e2957bd1f11525fe0c16e055f864d24175107cddf` | `9612ae7ecaa43bb418d99e02ada1f6acb01f2b69e1a5238ae7257beaf15bbf6a` |
| 報告，位於 `.runtime/m20/update-check/` | `save-windows.json` | `save-linux.json` |

報告中的 `commands` 保留實際命令、回覆、退出碼和時長，`http` 列出逐案請求，`initial` 和 `outcomes` 可比對續玩前後的摘要。每次執行會建立新的工作區和交易識別碼，因此應在同一報告內比較存檔及指標。實驗結束後僅清理這次建立的暫存目錄。

## 重現

從專案根目錄執行。兩個平台都要有可執行本機測試腳本的 Python 環境，含 `tuf`、`securesystemslib[crypto]` 和 `cryptography`，依賴版本見 [更新器建置清單](../../scripts/requirements-m20-updater.txt)。腳本會直接解開本機已信任的 `dist/B3D-M20-updater-17b4d51a`，比對封裝與執行檔摘要、檔案數目。測試倉取用 `.runtime/m20/{graphics,harbor,beacon}/packages` 的完整候選組。原生安裝器取自對應平台 Beacon 的已驗證 player 目錄。以下使用新報告名，已有檔案時腳本拒絕覆寫。

```powershell
& .runtime/m20/tuf-venv/Scripts/python.exe scripts/m20_update_save_check.py --report .runtime/m20/update-check/new-save-windows.json
$linuxHome = (wsl.exe --exec printenv HOME).Trim()
wsl.exe --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" scripts/m20_update_save_check.py --report .runtime/m20/update-check/new-save-linux.json
```

本次從 graphics `4611d0e336930b4f90e378c631473a2092c90449b739132a3ee23902a38c8868` 升級到 Beacon `17b4d51a1b7a5f2178ea390d7e80e369f1bf8f33bd3a8f33aae17f1ca42219b3`。空間案例使用更新器的預算參數。尚未實測實體磁碟耗盡、斷電或外部正式倉庫。更多背景見[獨立更新器](M20_UPDATE.md)、[存檔遷移](M20_SAVE.md)和[傳輸](M20_TRANSFER.md)。
