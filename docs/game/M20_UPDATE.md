# B3D 可攜更新器

這是本機測試用的選配工具。未簽核對外發行，沒有公共更新服務。原有玩家、專服、編輯器及 SDK 仍可各自離線安裝。一般遊玩請使用已解壓的 b3d-player。開發者若已有授權的測試倉，可用本工具取得已核可的產品版本。

## 使用條件

完整解壓目前平台的更新工具，保留同層的 `_internal`、`licenses` 及建置清單。Windows 用 `b3d-update.exe`，Linux 用 `./b3d-update`。先執行 `capabilities`，再用 `update --help` 查看參數。無須全域安裝 Python。

更新器不提供信任根或安裝器。管理者必須從可信的獨立管道取得初始 TUF 根檔、根檔 SHA-256、目標發行 ID 及先前已驗證的本機正式安裝器與其 SHA-256。每組信任資料持續沿用專屬可寫快取，保護其內容與權限。切換倉庫鏡像也應沿用原快取。不可依賴剛下載的未驗證檔案自行提供信任。測試金鑰只用於隔離測試，不用於正式環境。

## 從 CLI 更新

本機差分實驗版在 `capabilities` 列出 `optional_delta`。若已有前一版同產品的完整快取檔，可選加 `--delta-base-sha256` 並傳入舊壓縮檔的 SHA-256。工具只從目前信任的 TUF 目標取得差分，驗證重組的完整包後才會安裝。若差分不可用，仍可下載已授權的完整包。主信任驗證失敗時停止更新。下載量可能同時包括失敗的差分嘗試和完整包。這項功能預設關閉。

下面是 Windows PowerShell 範例。環境變數由管理者設定。以第一版安裝為例，若先前已有版本，請將 `none` 改為安裝器 inspect 所回報的當前 64 字元版本 ID。每個 `--target` 指向同一產品的獨立安裝根，不可互相重疊。只有 Linux 版本需要用 Linux 執行檔和私人本機目錄。

```powershell
.\b3d-update.exe update --repository $env:B3D_REPOSITORY `
  --root $env:B3D_ROOT_FILE --root-sha256 $env:B3D_ROOT_SHA256 `
  --installer $env:B3D_INSTALLER --installer-sha256 $env:B3D_INSTALLER_SHA256 `
  --cache "$HOME\B3D-Cache" --product player --release-id $env:B3D_RELEASE_ID `
  --expected-release-id none --idempotency-key first-player-install `
  --target "$HOME\B3D-Coast" --target "$HOME\B3D-Harbor"
```

- 倉庫提供 `metadata/` 與 `targets/`。目標含 `index.json` 及平台產品包。使用 HTTPS，僅本機回送測試可用 HTTP。更新器沿用 [TUF Updater](https://theupdateframework.readthedocs.io/en/latest/api/tuf.ngclient.updater.html) 驗證角色、簽章、時效和版本。另見[信任與版本](M20_TRUST.md)。
- 核對索引與產品長度及摘要後才會[分塊傳輸](M20_TRANSFER.md)。快取保留已驗證的塊、重組包及解壓來源。網路中斷後以同一組參數和同一個鍵重試。伺服器不支援範圍下載時會核對完整包。安裝根、信任根、原生安裝器和快取應分開管理。
- `--max-bytes` 分別限制該次傳輸新增的區塊與組裝檔預算、每個安裝根的安裝預算。解壓另外核對可用空間。該值不代表整體磁碟用量上限。更新器未自動清理共享快取。請勿刪除信任狀態再重試。
- 成功回傳 JSON，含 `result.trust`、`result.transfer` 與各目標的 `result.items`。退出碼 8 表示部分成功，查看 `error.details.items`。成功目標不會因其他目標失敗而回退。重送相同鍵及相同參數可核對之前的交易，不會重新切換已提交的目標。若有目標的當前版本不同，請重新檢查該目標，使用正確版本與新交易鍵獨立更新。
- 安裝器原生操作仍負責試啟動、切換、復原、移除與回退。網路或簽章檢查失敗時可直接執行先前已安裝的版本。工具沒有更改公開通道的權限。

## 實測範圍

Windows x64 和 WSL Ubuntu x64 各自在本機使用 HTTPS、臨時 CA 與短期 TUF 金鑰。先拒絕不受信任的伺服器憑證，之後只在測試子程序提供測試 CA。兩端實際執行三版更新、相同請求重送、部分失敗、缺簽、錯簽、過期及舊版拒絕。關閉服務後兩端各有兩個安裝根於第 5,207 步返港，終態摘要一致。Windows 編輯器另在第二個 4 MiB 塊中斷後續傳，重用首塊，補下 15,567,780 位元組。

此驗收限本機。尚未使用外部服務、正式簽署身分、乾淨實機、跨機實際網路或實體斷電。此工具與原八包分開交付。
