# B3D 四產品離線驗收工具

這個作業包可在 Windows x64 或 Ubuntu x64 逐一測試玩家、專服、SDK 和編輯器。只含測量與驗收工具。請另取當次的原封產品和 `index.json`。從管理者獨立取得工具包、索引的 SHA-256，以及本輪產品、平台、主機代號與一次性挑戰碼。

若作業包含 `M20_FIELD_EDITOR.md` 和 `M20_FIELD_NETWORK.md`，可依這兩份文件另做編輯器獨立視窗及內嵌專服串流、玩家與專服配對。編輯器必須在同一次委派加上 `--editor-extra`。配對採集另用專屬挑戰文件，不能使用本頁四產品挑戰碼替代。

## 準備

1. 先核對工具 ZIP 的可信摘要。Windows 可用 `Get-FileHash -Algorithm SHA256`，Linux 可用 `sha256sum`。核對無誤後解開整包。保留 Linux 腳本的 LF 換行。
2. 將受測產品的壓縮檔和 `index.json` 放在同一資料夾。每個任務只需要該平台的一個產品。不要先解壓產品。
3. 在一般帳戶的私人本機目錄操作。原始報告包含裝置與路徑，目錄和暫存位置請使用短且無身分資訊的名稱。玩家及專服的輸出不得位於一般家目錄。避免網路磁碟、禁止執行程式的掛載或他人可寫的目錄。Linux 檔案系統須能建立硬連結。
4. 從工具解開後含 `scripts` 的目錄執行。每次只執行一項，切換產品或重試請重新取得委派，包含 64 個小寫十六進位字元的挑戰碼和以小寫英文字母開頭、限小寫英文數字與連字號的匿名代號，代號最多 32 字元。輸出目錄必須尚未建立。

| 產品 | 條件及預期輸出 |
|---|---|
| `player` | 桌面及顯示驅動。Windows 測 D3D12 和 Vulkan，Linux 測 Vulkan。取得 5,207 步的燈塔路線、存檔、重開和帶挑戰碼的畫面。 |
| `server` | 可啟動本機專用伺服器。取得兩個世界、相容與錯版請求、步進、關閉和載入模組記錄。 |
| `sdk` | Python 3.11 以上、CMake 3.25 以上和 Ninja。Windows 需已載入 MSVC 2022 x64 及 Windows SDK 的開發命令環境。Linux 需 Clang 21、C++23、libcrypto.so.3 及 memfd。取得九次模組驗證紀錄及兩個編譯產物。 |
| `editor` | Python 3.11 以上、桌面及驅動。Linux 另需 Tk、SDL2 和 OpenSSL 3。量測修改路燈、獨立讀回與每後端四次畫面差異。此流程不含多人連線或編輯器串流。 |

Windows 需 64 位元 Windows PowerShell 5.1，亦可由 PowerShell 7 啟動。Ubuntu 需 Bash、awk、GNU coreutils、tar、gzip、ldconfig、grep 和 /proc。Linux 玩家另需 SDL2、OpenSSL 3。支援的 Vulkan 版本為 1.3 以上。玩家和專服的採集不依賴 Python 或編譯器。

## Windows

將管理者提供的產品資料夾、索引摘要、挑戰碼、代號及產品類型分別指定給 `$packages`、`$pin`、`$challenge`、`$alias` 和 `$mode`。將 `$private` 指向已建立的私人目錄。下例是共享電腦的本機演練。

```powershell
$new = Join-Path $private ('run-' + [guid]::NewGuid().ToString('N'))
if ($mode -in 'player','server') {
    .\scripts\m20_field.ps1 -Packages $packages -TrustedIndexSha256 $pin `
        -OutputDirectory $new -Challenge $challenge -Alias $alias -Mode $mode -SharedHost
} elseif ($mode -in 'sdk','editor') {
    $extra = @()
    if ($mode -eq 'sdk' -and $ninjaPin) { $extra = @('--ninja-sha256', $ninjaPin) }
    python -B scripts/m20_host_tools.py run (Join-Path $packages index.json) $pin `
        $new $mode $challenge $alias --shared-host @extra
    if ($LASTEXITCODE) { throw 'Collection failed' }
} else {
    throw 'Unknown product'
}
Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $new run.json)
```

若 Ninja 沒有版本資訊，量測 SDK 時可把管理者提供的工具 SHA-256 設為 `$ninjaPin`，由收集器核對後再執行版本查詢。不使用時將其設為 `$null`。

## Linux

將同一組輸入指定給 `packages`、`pin`、`challenge`、`alias` 和 `mode`。下例使用暫存磁碟，請先確認掛載條件適合並有足夠空間。

```bash
set -eu
private=$(mktemp -d /tmp/b3d-field-XXXXXXXX)
new="$private/run"
case "$mode" in
    player|server)
        bash scripts/m20_field.sh "$packages" "$pin" "$new" "$mode" "$challenge" "$alias" --shared-host
        ;;
    sdk|editor)
        python3 -B scripts/m20_host_tools.py run "$packages/index.json" "$pin" "$new" "$mode" "$challenge" "$alias" --shared-host
        ;;
    *) exit 2 ;;
esac
sha256sum "$new/run.json"
```

## 報告交接

以上指令在共用硬體上使用 `-SharedHost` 或 `--shared-host`。獨立實機可略去該選項，報告仍須另行驗明主機身分。WSL 固定記為共享。沒有 `run.json` 即代表本輪未完成，應保留錯誤紀錄，請勿剪貼舊報告。

交接時只取 `run.json`、`before.json`、`after.json` 及完整的 `host/evidence/`，保留相對路徑、原始位元組和每輪清單。不要附上其他工作資料、產品包或授權資料。報告含路徑及裝置資訊，只能交給指定驗收者。SDK 原生模組只用於摘要核對，驗收端不得執行回傳模組。

管理者獨立核對執行環境、委派、時間、索引和證據，並依主機身分與審核流程簽核。僅能執行工具或產生清單，無法自行取得外機資格或發行授權。
