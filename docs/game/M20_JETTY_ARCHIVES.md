# Jetty 獨立編輯器本機封裝

[封裝程式](../../scripts/m20_jetty_archive.py)把獨立編輯器、同層的創作 CLI、[入門說明](../../examples/jetty/START.md)和[雙世界範例](../../examples/jetty/two_worlds.py)做成一個離線壓縮檔。使用者只需解開所在平台的 ZIP 或 tar.gz，保留隱藏目錄，再閱讀 `START.md`。此預覽沒有簽署或對外發行，未切換 Inlet。

## 對照本機成品

[歸檔摘要](M20_JETTY_ARCHIVES.json)的 `archive_sha256` 對應整個壓縮檔，`inventory_sha256` 對應各平台旁的 `files.json`。後者逐一列出封裝路徑、位元組數、SHA-256 和封裝權限。Windows 的編輯器採用 `1d2f1b2`，Linux 採用 `7d9f157`。兩端的短指令入口均使用 `2c30fda`。本機目錄名中的 `aa96688` 只代表初始來源。

在專案根目錄使用 Python 3.11 以上，可直接核對兩份壓縮檔，無須解開或執行其中的程式。先從可信的提交取得摘要，再以 PowerShell 執行。

```powershell
$report = Get-Content docs/game/M20_JETTY_ARCHIVES.json -Raw | ConvertFrom-Json
foreach ($item in $report.products) {
    $platform = $item.platform
    python -I -B scripts/m20_jetty_archive.py verify --platform $platform --output "dist/B3D-Jetty-aa96688/$platform" --inventory-sha256 $item.inventory_sha256
    if ($LASTEXITCODE) { throw "Archive verification failed for $platform" }
}
```

工具先確認清單與壓縮檔摘要，再依序比對壓縮檔內每一個普通檔案的路徑、長度、權限及內容摘要。另加 `--root` 可在原平台比對已解開的產品。若下載檔缺少獨立可信的摘要，僅從同一目錄讀回清單不能證明來源。

## 從已核准的獨立目錄重建

先依[建置與複驗](M20_JETTY_BUILD.md)核對來源和原生建置，再完成[短指令入口](M20_JETTY_CLI.md)。以下假設產物位於新目錄 `Jetty`，只供建置者寫入且封裝期間無人改動。封裝工具依平台標示指定版本，不會自行推斷任意執行檔的來源。建置時請使用乾淨的 Python 環境，並先檢視編輯器內容。工具會擋下主要執行檔中可辨識的當前使用者家目錄與工作樹路徑，無法辨識所有個人資料。

Windows PowerShell

```powershell
Copy-Item examples/jetty/START.md,examples/jetty/two_worlds.py -Destination Jetty
python -I -B scripts/m20_jetty_archive.py pack --platform windows-x64 --root Jetty --output archive-windows
```

Linux Bash

```bash
cp examples/jetty/{START.md,two_worlds.py} Jetty/
python3 -I -B scripts/m20_jetty_archive.py pack --platform linux-x64 --root Jetty --output archive-linux
```

只收錄同層的 `b3d.exe` 或 `b3d`、兩份入門檔案及 `editor/`。Linux 保留檔案的可執行屬性，封裝模式規範化為 0755 或 0644。工具在暫存目錄逐項複驗後建立壓縮檔與清單，拒絕覆寫。編譯器、解譯器和壓縮函式庫可能影響結果，重建時應使用該次輸出的新摘要。

## 雙平台實測

| 產品 | 封裝檔案數 | 壓縮位元組 | 展開位元組 |
|---|---:|---:|---:|
| Windows x64 ZIP | 2,142 | 19,786,580 | 51,981,427 |
| Linux x64 tar.gz | 159 | 6,747,425 | 16,839,822 |

Windows 原先的宿主含建置者的 Python 路徑，路徑檢查拒絕了該副本。修正後才封裝 Windows ZIP。兩端的入門檔案相同。Windows 及同機 WSL2 各將本平台的壓縮檔解到含中文與空格的新路徑，再從另一目錄以[啟動器檢查](../../scripts/jetty_cli/check.py)建立及重讀相對工作空間，驗證 Unicode 參數、標準輸入、逐行串流、結束碼 0、2、8 和 NPC 轉向欄位。複驗後所有產品檔案均未變動。

最後分別以解開的目錄當作 `--root` 重新執行 `pack` 到新目錄，兩個平台的壓縮檔與對應清單各自和原件逐位元相同。此測試沿用同一組產品檔案，不涵蓋重新編譯或獨立主機資格。
