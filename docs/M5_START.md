# B3D 0.5.0 · Windows x64 快速開始

先解壓整個 ZIP，保留所有子目錄。在有 b3d.exe 的資料夾開啟 PowerShell，依序執行下列指令。一般創作不需要另裝 Python 或編譯器。

## 1. 確認啟動方式

完整版 full 隨附 Blender 4.5.18 LTS，可離線使用。精簡版 core 需要本機 Blender。若要手動選擇執行檔，可在同一個 PowerShell 視窗設定 `$env:B3D_BLENDER = 'D:\Blender\blender.exe'`，請換成實際位置。設定只影響這個終端與子程序。

```powershell
.\b3d.exe --version
.\b3d.exe doctor --json
.\b3d.exe engine list --json
```

確認 Blender 可使用再繼續。若要保留多個產品版本，可依套件內的 docs/M5_INSTALL.md 安裝到自己的目錄。可攜模式直接從解壓位置執行。

## 2. 用一個命令建造燈塔

工作空間放在個人資料夾內，與應用程式分開。每次範例都會建立新的工作空間。

```powershell
$ws = Join-Path $HOME ('B3D-Projects\Beacon-' + (Get-Date -Format yyyyMMdd-HHmmss))
.\b3d.exe workspace init Beacon --path $ws --json
$reply = .\b3d.exe scene create --workspace $ws --name Beacon --file .\examples\start\lighthouse.json --json | ConvertFrom-Json
if (-not $reply.success) { throw $reply.error.message }
$reply.result.artifacts.blend
$reply.result.results[-1].path
```

最後兩行分別列出可編輯的 Blender 原生檔及預覽圖。請保存工作空間路徑，讓下一個終端或 AI 能接手。直接在 Blender 手動編輯原生檔時，請另存副本，保留 B3D 已提交的版本。

## 3. 在另一個終端或 AI 繼續

讓 AI 知道 b3d.exe 的完整路徑和上一步的工作空間路徑即可。可提供以下任務指示。

> 請先用 capabilities --json 查詢本機支援的操作，讀取工作空間的 scene list 及 Beacon 的 scene inspect。請告訴我有哪些物件，並從俯視角度產生預覽，保留原來的檔案。

```powershell
.\b3d.exe scene list --workspace $ws --json
.\b3d.exe scene inspect --workspace $ws --scene Beacon --json
.\b3d.exe render image --workspace $ws --scene Beacon --angle top --json
```

新開的 PowerShell 需先設定 `$ws` 為先前的實際工作空間位置。命令預設輸出人類可讀結果，附加 --json 可讓用戶端解析。遇到錯誤先檢查 success 和 error，再決定是否重試。

## 4. 搬移專案

使用 workspace export 產生專案封裝，將整個封裝複製到新位置，用 workspace import 還原至尚不存在的目錄。請先查閱 docs/M5_MIGRATION.md。若使用過自訂引擎，先檢查相依版本和缺少的原生節點，再決定是否將幾何烘焙為普通網格。保留原工作空間，可回到原版繼續編輯。

## 其他指南

- docs/M5_ENGINES.md 說明如何使用本機多個 Blender。
- docs/M3_SCENES.md 與 docs/M3_CREATIVE.md 說明如何用多步操作建模、預覽與匯出。
- docs/M5_NOTICES.md 說明第三方程式及來源。開發用指令、測試、絕對路徑與開發機的示範輸出不屬於執行套件的安裝要求。

本版以 Windows x64 本機使用為目標。工具鏈、Blender 原始碼與開發分支需要另外準備。自訂引擎建置只使用可信任的原始碼。
