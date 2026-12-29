# M20-A01、A02　Linux 最小執行環境

[候選 17b4d51a](M20_PREVIEW.json) 的 Linux 玩家和專服在 WSL2 Ubuntu 各自獨立的臨時檔案系統完成無視窗測試。兩者都沒有掛入工作樹、Python、Blender、編譯工具、顯示服務或 GPU 裝置。使用開發機的系統庫及核心，仍待乾淨實機、圖形後端和異機連線驗收。

## 重驗

從工作樹根目錄執行[驗收程式](../../scripts/m20_minimal_host.py)。宿主端使用 Ubuntu、一般帳戶、Python 3.14、ldd 和 bubblewrap 0.11.1。需能建立使用者、掛載、程序與網路命名空間。缺少這些能力時驗收失敗，不會改用權限較高的帳戶。輸出路徑須為新檔案。

```powershell
wsl -d Ubuntu --exec python3 -B scripts/m20_minimal_host.py .runtime/m20/minimal-repeat.json
```

1. 宿主端用本次核可的索引摘要及封裝摘要比對 `dist/B3D-M20-preview-17b4d51a/` 的兩包原檔。在 Linux 私有暫存目錄解壓，依各自的動態連結清單逐檔掛入唯讀執行庫。測試程式只針對已核可的候選使用 ldd。
2. 每次建立新環境時清空環境變數，使用獨立的程序、網路及 IPC 命名空間，移除 Linux capabilities。產品唯讀掛入 `/離線 測試`，每個產品各有一個可寫的私有 `/state`。每次啟動玩家和每輪專服均重新建立命名空間，只有同一產品的資料目錄得以延續。
3. 玩家只掛入玩家包與 48 份動態連結檔，含載入器、SDL、Vulkan 載入器和音訊庫。三次分別直跑、存檔及載入，渲染後端均回報 `none`。第 300 步停下時回傳 `tick_budget` 且成功存檔。重開後與直跑同樣點亮燈塔、返港並獲得一次獎勵。兩次均在第 5,207 步完成，任務摘要與候選一致。讀取前後原檔 SHA-256 相同。
4. 專服只掛入專服包、玩家包的 `b3d-client`、系統 `dash` 及 8 份動態連結檔，含載入器。dash 負責在同一網路命名空間接續呼叫各項命令。此環境沒有 SDL、Vulkan、X11、Wayland 或音訊庫。控制程序回報四個 UID 均為 1000，`CapEff` 為零。

## 專服兩次啟動

12 筆操作核對兩個世界的六欄交握。傳入不同的 `simulation_digest` 得到 `REVISION_CONFLICT`，正確客戶端可加入。關閉後使用同一權威檢查點在新環境重新啟動。以下每組數字依序為 `island` 和 `control`。角色數與即時連線數分別來自 `active_players` 和 `connections`。

| 檢查時點 | 步數 | 角色數 | 連線數 |
|---|---|---|---|
| 首次啟動 | 0、0 | 0、0 | 0、0 |
| 一名玩家加入，只推進 island | 12、0 | 1、0 | 1、0 |
| 停服後重開 | 12、0 | 1、0 | 0、0 |
| 只推進 control | 12、3 | 1、0 | 0、0 |

本機報告 `.runtime/m20/minimal-17b4d51a.json` 的 SHA-256 為 `76a8f500b9f0926eca49cee5afff533fd95ecd30de494848e81cadc9cdb97f7a`。核心為 `6.18.33.1-microsoft-standard-WSL2`。報告記錄實際掛載參數、依賴與執行檔摘要、玩家命令、專服請求及回應摘要、檢查點和觀測值。連線身分會重新產生，重驗應比較觀測值。其他載入與裝置檢查見[程序追蹤](M20_TRACE.md)，實機攜帶流程見[離線主機檢查](M20_HOST.md)。
