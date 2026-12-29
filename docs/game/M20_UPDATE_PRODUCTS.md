# M20 專服與 SDK 更新驗收

Windows x64 與同機 WSL Ubuntu x64 各使用已解壓的[可攜更新器](M20_UPDATE.md)和玩家包內的原生安裝器。兩份執行檔的 SHA-256 均先與[驗收摘要](M20_UPDATE_RESULTS.json)核對。每個平台各設一個臨時 HTTPS 倉與一份共用快取，專服與 SDK 分別安裝到兩個新目錄。只在測試子程序信任臨時 CA。

兩個產品都先安裝 `67d3b968`，再指定預期的舊發行 ID 升級到 `17b4d51a`。每次安裝或升級後重送相同命令，核對交易收據、安裝狀態摘要與下載量。隨後由原生安裝器獨立執行 `game.install.inspect`，核對當前版本、保留的舊版、受信任的索引及清單摘要。對當前版本的每個清單檔案核對 SHA-256，再從該版本目錄啟動產品。

| 平台與產品 | 初裝下載位元組 | 升級下載位元組 | 每版核對檔數 | 兩次重送合計下載產品位元組 |
|---|---:|---:|---:|---:|
| Windows 專服 | 1,798,382 | 1,815,291 | 10 | 0 |
| Windows SDK | 562,276 | 573,792 | 18 | 0 |
| Linux 專服 | 2,334,459 | 2,359,196 | 10 | 0 |
| Linux SDK | 329,206 | 347,067 | 18 | 0 |

兩平台各完成 16 次命令和 26 次 HTTPS 請求。八次重送都沿用原收據，安裝狀態摘要沒有變動。重送仍會核對倉庫中繼資料。

- 兩版 `b3d-server --schema` 都列出啟動、推進及停止世界的操作。
- 兩版 `b3d-sdk schema` 都宣告 `b3d.counter/1` 與建置、檢查及執行命令。另核對標頭、範例、建置檔與連結庫。

本項只驗證更新流程及安裝後的介面和內容。實際連線與模組建置分別見[專服驗收](M20_HEADLESS.md)與 [SDK 驗收](M20_SDK.md)。未使用正式倉、外部網路或執行中專服的交接流程。

## 重驗

從專案根目錄執行。需要 [TUF 測試環境](M20_TRUST.md)、本機 `.runtime/m20` 內 graphics、harbor、beacon 三批封裝和已驗收的 beacon 離線玩家目錄。更新器請完整解壓，Linux 放在可執行的 Linux 檔案系統。將 `B3D_UPDATER` 設為對應執行檔路徑。每次選用尚不存在的報告檔名。

Windows PowerShell

```powershell
python -B scripts/m20_update_products.py --updater "$env:B3D_UPDATER" --report .runtime/m20/update-check/products-windows-new.json
```

Linux

```sh
python -B scripts/m20_update_products.py --updater "$B3D_UPDATER" --report .runtime/m20/update-check/products-linux-new.json
```

本次報告保留於 `.runtime/m20/update-check/`。以下 SHA-256 只適用本次檔案。重跑會產生新的測試金鑰、時間及臨時目錄。

| 報告 | SHA-256 |
|---|---|
| `products-windows.json` | `63925d0364c8711a4c44ce34fb232ef056f55b00d92eca6e6651260dce899b3e` |
| `products-linux.json` | `f606c1e89552568c6d269964e72b8d3441ac46efd575aa6fd3cdaaff98f41be1` |
