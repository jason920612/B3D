# M20 本機安裝工具

隨候選包提供的 `b3d-install` 只處理已解壓且由本機操作者明確信任的索引。沒有連線、下載、簽署或更改發行通道的能力。未取得可信索引摘要時停止安裝。從同一個未受信任的下載目錄自行算出的摘要不能證明來源。

需要從測試倉庫取得產品包時，另用[可攜更新器](M20_UPDATE.md)完成驗證與下載。它會呼叫本機的原生安裝工具。

## 首次使用

Windows 在解壓目錄執行下列命令。Linux 改用 `./b3d-install` 和 `linux-x64`。程式讀取 UTF-8 JSON，安裝根、來源目錄和索引須為絕對路徑。請選用使用者專屬、無連結或接合點的本機目錄。每個安裝根只管理一種產品。

```powershell
.\b3d-install.exe capabilities
.\b3d-install.exe schema
Get-Content .\request.json -Raw -Encoding utf8 | .\b3d-install.exe --json
```

PowerShell 7 預設使用 UTF-8。首裝請求範例如下。兩個摘要欄位要用真實的 64 字元小寫十六進位值取代。`release_id` 對應索引內的識別碼，`trusted_index_sha256` 對應完整索引檔位元組的 SHA-256。

```json
{
  "protocol": "1.0",
  "request_id": "coast-first",
  "operation": "game.install.update",
  "targets": ["D:/遊戲/海岸"],
  "parameters": {
    "product": "player",
    "platform": "windows-x64",
    "expected_release_id": null,
    "release_id": "<release_id>",
    "index_path": "D:/候選/index.json",
    "trusted_index_sha256": "<trusted_index_sha256>",
    "source": "D:/候選/玩家解壓目錄"
  },
  "options": {"idempotency_key": "coast-first-install"}
}
```

| 操作 | 參數與作用 |
|---|---|
| `game.install.inspect` | `parameters` 傳空物件即可。唯讀列出每個版本、逐版內容是否吻合、已驗內容總位元組、目前路徑、最近一次交易日誌與保留目錄。 |
| `game.install.update` | 參數同上，更新時 `expected_release_id` 填目前版本。可用 `max_bytes` 限制本次可用容量。保留舊版，複製整包，驗證清單和所有檔案，執行產品能力查詢並重驗後才切換。 |
| `game.install.rollback` | `expected_release_id` 填目前版本，`release_id` 填該根仍安裝的版本。重驗和試啟動通過後切換。 |
| `game.install.remove` | 同樣兩個欄位，`release_id` 改填待移除版本。多版共存時要先切離該版。請先結束程式、停止伺服器與外部工具，從解壓目錄執行安裝工具。 |

每筆寫入需要獨立的 `options.idempotency_key`。相同請求重送會回傳原交易收據和當下狀態。不同內容沿用同一鍵回 `IDEMPOTENCY_CONFLICT`。版本不符回 `REVISION_CONFLICT`。多目標逐一處理，有成功也有失敗時在 `error.details.items` 逐項列出。各根互不回退。

## 中斷與檔案保留

`.b3d-install/state.json` 是單一原子指標，存放已安裝版本、目前版本與交易收據。寫入者使用獨立鎖檔互斥。重啟後執行 `inspect`，只使用 `current` 對應且 `verified` 為真的 `path`。最近交易未寫完確認紀錄時，`recovery` 依指標交易號顯示 `previous_preserved` 或 `committed`。複製失敗和中斷後未登錄的目錄列在 `retained`，不會啟動，須人工核對所有權後再清理。容量預檢包含完整新內容與狀態寫入預留空間，原有版本繼續占用磁碟。

已安裝內容應保持唯讀。新增檔案、清單不符、已知執行中程式會阻止移除。工具只辨認可查到執行路徑的程序，未涵蓋其他身分、任意外部載入的共享程式庫及檢查後才啟動的程序。存檔、專案、設定請放在版本目錄外。工具不負責存檔格式遷移、伺服器場次移交、共用塊引用管理或差分下載。

## 重現本機實驗

單獨建置的測試版才能用測試腳本觸發程序中斷。正式整合建置不開啟中斷點。使用 Windows x64 MSVC 開發環境執行以下步驟。

```powershell
.\scripts\build_m6.ps1 -EnvironmentOnly
cmake -S game/release/install -B .runtime/m20/install -G Ninja -DCMAKE_BUILD_TYPE=Release -DB3D_INSTALL_FAULT_TEST=ON
cmake --build .runtime/m20/install
python scripts/m20_install_check.py .runtime/m20/install/b3d-install.exe --report .runtime/m20/test-install.json
```

不帶 `--old`、`--new` 時使用測試資料，把安裝工具複製為假 SDK 程式，只驗證安裝交易。以真實產物測試時，加上 `--old 舊索引 舊解壓目錄 --new 新索引 新解壓目錄`，兩者須屬於同一產品和平台並具有不同的發行識別碼。測試腳本只適用於本機自行建置且已信任的資料，它會計算並傳入所選索引的雜湊。報告包含命令輸入、輸出、結束碼、版本狀態及外部測試存檔摘要。

## 首輪實測

下面兩次測試直接使用 `scripts/m20_candidate.py --channels` 建立的兩份本機 SDK 候選，分別解壓到臨時目錄，再執行第一包裡的安裝工具。Windows 在 PowerShell 執行第一行，WSL Ubuntu 在專案根執行第二行。WSL 的解壓和安裝根位於 Linux 檔案系統，以保留 tar 執行位元。

```text
python scripts/m20_install_check.py --candidates .runtime/m20/windows-proof --report .runtime/m20/install-win.candidate.json
python3 scripts/m20_install_check.py --candidates .runtime/m20/linux-proof --report .runtime/m20/install-linux.candidate.json
python scripts/m20_install_check.py .runtime/m20/install/b3d-install.exe --candidates .runtime/m20/windows-proof --report .runtime/m20/install-win.candidate-crash.json
```

| 環境 | 首裝 release_id | 更新 release_id | 結果 |
|---|---|---|---|
| Windows x64 | `b6d95aa9b58387b43c407fcbd802e350f275545eeda6100aee3f3fe1804244b7` | `75b0eb139e8f67bb54743c82c8b5fd0cec1387dcaa6db22f0c4f46ff48c3cc41` | 19 次請求符合預期 |
| WSL Ubuntu x64 | `d3b9c48caaea3edbaad32bb202ef9c4edac8461397abeb156d76ca1c8c54ed01` | `cf77d3142414635b1b9ffec83edb9ce79626948aa009269dd9ddbf88a1b3ffbf` | 19 次請求符合預期 |

- **M20-A07 部分驗證。** 真實 SDK 包測過首裝、冪等重送、過期版本、容量預算不足、錯誤索引摘要、解壓後單檔異動及完整更新。第三行改以 Windows 測試版安裝工具處理同一批 SDK 包，24 次請求符合預期。複製中和切換前中斷後讀到完整舊版，切換後中斷則讀到完整新版。另以臨時套件通過 26 次請求，含無效程式試啟動失敗。未驗證線上簽章、網路下載中斷、實體磁碟寫滿或斷電復原。
- **M20-A08 部分驗證。** 兩個 SDK 候選可共存、切回及移除，未列入清單的檔案會阻止移除。驗證用兩份外部測試資料模擬不同進度，未做玩家存檔遷移或重開試玩。候選採同一版 SDK 程式，兩次封裝的發行資訊不同。未測共用塊引用及服務移交。

## 玩家包的實際存讀與回退

兩個連續八包候選 `580ebd0dbbf32d9c2f7799fd31431177465bbcffca89fd43b8f9595d8c5149b8` 和 `505fb9788da9c2ad8932564ca7815edb670cf381cffdec74069b27ba22f885fd` 已分別在 Windows、WSL Ubuntu 完成下列流程。報告位於 `.runtime/m20/player-win.json` 及 `.runtime/m20/player-linux.json`。僅適用於本機自行建置的可信來源。

```text
python scripts/m20_install_check.py --pair .runtime/m20/candidate/packages/index.json .runtime/m20/release/packages/index.json --product player --report .runtime/m20/player-win.json
```

兩平台各完成 19 次安裝操作與三次已安裝的玩家啟動。初版先推進 300 步，任務未完成回傳 `tick_budget`，存檔成功。更新後複製舊進度並讀取副本，繼續至任務完成，另存新進度。回退後重開舊檔也能抵達相同終點。移除新版時兩份進度摘要仍不變。兩次封裝的玩家執行檔相同，只驗證 `island.save.1` 同格式共存及進度隔離，未驗證跨格式轉換。

Linux 安裝與玩家存檔需要私人檔案權限。WSL 的 Windows 掛載磁碟可能回報 `PERMISSION_DENIED`，請把安裝根及存檔放在 Linux 家目錄。

後續 [M20-A08 跨格式實測](M20_SAVE.md) 使用兩個不同版本的玩家包。更新後由新版玩家執行 `--migrate-save`，安裝工具只切換程式版本。回退時仍使用第一版原檔。

