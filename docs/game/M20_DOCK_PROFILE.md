# M20-A01　玩家換目錄後續玩碼頭任務

[通用程序追蹤](M20_TRACE.md)驗證預設燈塔及其圖形後端。這裡另驗證[雨天碼頭](M17_PLAYER.md)玩家在駕車中存檔，把一個存檔複製到全新的目錄後，能否在沒有原暫存檔及環境設定的情況下完成剩餘任務。

## Foundry 實測

候選 `72725643fe86b3b4bcca822a2f14e34e1a96be3156ac26e3273318cfdae332fc` 的索引 SHA-256 為 `80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b`。兩平台各自直跑、讀回自己的存檔及接手對方的存檔，六次均在第 5,602 步返港。兩次跨平台接手均只複製第 2,800 步的存檔。Linux 最小環境也以 Linux 存檔完成任務。七次終態均為 `4366004e7d9cce28f71592e46f8702d16538dda76f0c626aeeae85d6ed72722d`，效果物理摘要亦一致。[逐項結果](M20_FOUNDRY_PROFILE.json)保留執行檔、存檔、原始日誌及畫面摘要。

| 碼頭玩家 | 直跑 | 駕車中存檔 | 在新目錄續玩 | 讀取另一平台的存檔 |
|---|---:|---:|---:|---:|
| Windows 載入映像／開檔路徑 | 25／8 | 25／15 | 24／8 | 25／9 |
| WSL2 執行映射／開檔路徑 | 47／49 | 47／52 | 47／50 | 47／50 |

在這兩份存檔中，逐欄比較 JSON 的差異共四處。實例識別碼各自產生，髮束第 14 個綁定點與其曲線綁定點的第一個分量分別為 `0.25637774200559393` 與 `0.2563777420055939`，檔內 SHA-256 也不同。跨平台接手成功只證明此案例的玩法可接續，不保證展示物或整份存檔逐位元相同。

Linux 最小環境掛入 48 份系統庫，其中 47 份在 strace 觀測到執行映射，另有系統載入器 `ld-linux-x86-64.so.2`。燈塔任務的視窗追蹤則由 RTX 4060 分別處理 D3D12、Vulkan，WSL2 使用 llvmpipe 軟體渲染。三份追蹤均重播 120 步，另以無視窗重開後在第 5,207 步完成。

本機原始資料放在 Windows 的 `.runtime/m20/foundry-profile-win`、`.runtime/m20/foundry-exchange-win`，以及 Ubuntu 的 `$HOME/foundry-profile-linux`、`$HOME/foundry-exchange-linux`。燈塔資料位於 `.runtime/m20/foundry/trace-windows` 及 `trace-linux`。

## 觀察方式

- 由[隔離玩家驗收腳本](../../scripts/m20_dock_profile.py)以獨立取得的索引摘要核准包，透過 `m20_stage` 解壓到 `離線 玩家/player`。只解開玩家包，使用前後核對清單、成員、權限及摘要。
- 三個程序各使用獨立工作目錄、主目錄及暫存目錄。第一個無視窗直跑返港。第二個在第 2,800 步確認倉庫已開、已取得裝備、正在開車，因達步數上限以退出碼 1 存檔離開。第三個只帶入第二個目錄的 `dock.save`，不指定情境，讀取後完成返港並取得一次獎勵。比較直跑與續玩的終點步數、權威摘要及物理效果摘要。原存檔和副本都不得改變。
- Windows 為各程序指定獨立的 `USERPROFILE`、`APPDATA`、`LOCALAPPDATA` 及暫存路徑，搜尋路徑只放系統的 System32。Linux 指定獨立的 `HOME`、`XDG_*` 及暫存路徑。追蹤工具可使用額外執行庫，但啟動玩家時移除該設定。
- Linux 再以[最小環境](M20_MINIMAL.md)從同一個駕車存檔重開一次。每個掛載的動態連結檔都記錄雜湊。另將三次追蹤到的可執行檔案映射逐一核對是否來自這組執行庫。
- `report.json` 存放原始追蹤的摘要、各程序開檔清單及模組來源。Windows CDB 會記錄嘗試開啟的名稱，包含失敗和相對路徑。初始載入前的開檔不在追蹤範圍，若 ntdll.dll 只有名稱會另列。Linux strace 只統計有傳回路徑的成功開檔及執行映射。模組來自系統目錄無法證明整台電腦符合產品的最低系統需求。

精簡環境改變程序收到的設定。它不會建立新的作業系統帳戶，也未移除開發機原有的工具，Windows 登錄及使用者權限仍沿用原帳戶。Linux 最小環境使用原核心和系統庫。這些結果無法單獨證明乾淨實機已驗收，`clean_host_verified` 維持 `false`。此處的碼頭任務不測圖形，另由[雙平台 QA](M20_QA.md)提供燈塔任務的 120 步圖形回放。

## 重驗

於專案根目錄使用已核准的當地候選、Windows x64 CDB、WSL Ubuntu 的 strace、ldd 與 bubblewrap。僅以一般使用者在可建立使用者命名空間的環境操作，不能建立時保留失敗狀態。以下的輸出目錄必須為新名稱。所有原始日誌存放於本機，內含絕對路徑。

Windows PowerShell

```powershell
$base = '.runtime/m20/foundry'
$pin = '<獨立取得的可信索引 SHA-256>'
python -X utf8 -B scripts/m20_dock_profile.py "$base/packages/index.json" --index-sha256 $pin --tool .runtime/m20/trace-tools/amd64/cdb.exe --output .runtime/m20/profile-win
```

WSL Ubuntu 從同一工作樹啟動。原始輸出需放在 Linux 私有目錄，以便保留檔案權限。若已安裝系統版 strace，可改用 `--tool /usr/bin/strace` 並省略 `--trace-lib`。

```bash
pin='<獨立取得的可信索引 SHA-256>'
out="$HOME/profile-linux"
python3 -X utf8 -B scripts/m20_dock_profile.py .runtime/m20/foundry/packages/index.json \
  --index-sha256 "$pin" --output "$out" --tool .runtime/m20/trace-tools/usr/bin/strace \
  --trace-lib .runtime/m20/trace-tools/usr/lib/x86_64-linux-gnu
```

兩平台都完成初測後，另指定新目錄交叉讀檔。此處沿用前文各平台的變數，Windows 透過 WSL 共用路徑讀取 Linux 的驗收報告及存檔。若換用其他發行版，需調整 `Ubuntu` 名稱。

```powershell
$linuxHome = (wsl.exe -d Ubuntu --exec printenv HOME).Trim()
$peer = "\\wsl.localhost\Ubuntu$($linuxHome.Replace('/','\'))\profile-linux"
python -X utf8 -B scripts/m20_dock_profile.py "$base/packages/index.json" --index-sha256 $pin --tool .runtime/m20/trace-tools/amd64/cdb.exe --output .runtime/m20/exchange-win --peer "$peer"
```

```bash
python3 -X utf8 -B scripts/m20_dock_profile.py .runtime/m20/foundry/packages/index.json \
  --index-sha256 "$pin" --output "$HOME/exchange-linux" --peer .runtime/m20/profile-win \
  --tool .runtime/m20/trace-tools/usr/bin/strace --trace-lib .runtime/m20/trace-tools/usr/lib/x86_64-linux-gnu
```

同一版 QA 的 `trace-windows` 和 `trace-linux` 完成後，可在 WSL 執行[跨平台彙整](../../scripts/m20_dock_profile_report.py)。它會重新核對兩個平台的 15 份玩家追蹤日誌、三張圖形擷取及六個存檔，並核對各平台的直跑及續玩終態。這項檢查不含伺服器。

```bash
python3 -X utf8 -B scripts/m20_dock_profile_report.py .runtime/m20/foundry \
  --index-sha256 "$pin" --windows .runtime/m20/profile-win --linux "$out" \
  --exchange-windows .runtime/m20/exchange-win --exchange-linux "$HOME/exchange-linux" \
  --output .runtime/m20/profile-summary.json
```
