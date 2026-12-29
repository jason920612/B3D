# B3D 0.5.0 · Windows x64 離線安裝

可直接解壓 ZIP 執行 `b3d.exe`。若要同時保留不同版本、切換版本或驗證已安裝內容，請用套件內的 `setup.exe`。程式使用 Windows 的 .NET Framework 4.8，安裝到使用者可寫目錄即可，無須系統 Python、管理員權限、網路連線或編譯器。安裝器不修改登錄檔、檔案關聯和 PATH。

## 安裝或升級

建議選用較短的獨立目錄，避免 Windows 上部分工具的路徑長度限制。工作空間請放在安裝目錄外。完整包包含 Blender，檔案較大，安裝時會在目標磁碟暫存一份完整解壓內容。

在解壓後的目錄雙擊 `setup.exe` 會將此版安裝至 `%LOCALAPPDATA%\B3D`。如已有與壓縮包放在一起的獨立 `setup.exe`，也可直接指定 ZIP 路徑。若同一目錄有多個 ZIP 且沒有指定來源，優先選擇 full 版，建議明確指定所需的套件名稱。

```powershell
$dest = Join-Path $env:LOCALAPPDATA 'B3D'
$zip = '.\B3D-0.5.0-windows-x64-full.zip'
.\setup.exe -Package $zip -Destination $dest
if ($LASTEXITCODE -ne 0) { throw '安裝未完成，請檢查輸出訊息' }
& "$dest\b3d.cmd" --version
& "$dest\b3d.cmd" doctor --json
```

從已解壓目錄安裝時省略 `-Package`。另可用 `-Package` 指定含 `manifest.json` 的已解壓目錄。若已有 Blender，可選核心包，並在目前終端以 `$env:B3D_BLENDER = 'D:\Blender\blender.exe'` 指定外接引擎。

安裝器會讀取同名 ZIP 的 `.sha256` 附檔（若存在），再逐一核對清單中的檔案大小與 SHA-256。僅使用可信任來源，摘要能發現資料損壞，無法單獨驗明發行者身分。完整驗證通過後才更新入口。版本位於 `releases\<版本>-<core 或 full>-<清單摘要前十二碼>`，相同版本號且內容不同的套件可並存。升級時沿用相同目的地，改用新套件再執行一次安裝。

安裝完成後，請從固定的 `$dest\b3d.cmd` 呼叫目前版本。若 AI 或其他程式需要執行檔絕對路徑，可讀取輸出 JSON 的 `executable` 欄位。這條路徑只對應指定版本，切換版本後須重新查詢。安裝器也附有相同介面的 `setup.cmd`。

## 驗證、切換與回退

在來源 ZIP 的同層或解壓後的目錄執行。下列命令以相同的 `$dest` 為例。

```powershell
.\setup.exe -Action Verify -Destination $dest
$state = .\setup.exe -Action List -Destination $dest | ConvertFrom-Json
$state.active
$state.releases
if ($state.releases.Count -gt 1) {
    .\setup.exe -Action Switch -Release $state.releases[1] -Destination $dest
    .\setup.exe -Action Rollback -Destination $dest
}
```

`Verify` 核對作用中版本的清單與檔案。`Switch` 驗證並選用指定版本。`Rollback` 驗證並回到上一個版本。這些操作只影響之後透過固定入口啟動的程序。要切換工作空間的特定 Blender 建置，請另見 [引擎通道](M4_CHANNELS.md)。

## 移除

先關閉正在使用該安裝的 B3D 程序和 Blender 視窗。從獨立的 `setup.exe` 或未安裝的解壓副本執行移除，不要在待移除版本內執行。兩種方式擇一。

```powershell
# 只移除指定版本。若仍有其他版本則可繼續從 b3d.cmd 使用。
.\setup.exe -Action Remove -Release $state.active -Destination $dest

# 或移除該目的地的全部受管理版本。
.\setup.exe -Action Remove -Destination $dest
```

移除前檢查安裝檔是否仍在使用。未列入清單的個人資料及內容已改動的檔案會保留。移除後若舊版本資料夾仍存在，請先檢視並另存個人資料，避免重新安裝到同一路徑發生衝突。請勿手動修改受管理的 `b3d.cmd` 或 `manifest.json`。安裝器無法辨認時會拒絕移除。

安裝器回傳單行 UTF-8 JSON。成功時退出碼是 0，失敗時是 1，請查閱 `error`。其他使用方式可執行 `setup.exe --help`。更多範例請見[快速開始](M5_START.md)。
