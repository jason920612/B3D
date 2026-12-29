# M5 · 在同一工作空間使用多個 Blender 版本

以下指令在已解壓的 Windows 發行目錄中以 PowerShell 執行。使用開發目錄時，將 `.\b3d.exe` 換成 `.\b3d.cmd`。僅指定可信任的本機 Blender，探測會執行該程式的 `--version`。

## 選擇起始引擎

full 內附 Blender 4.5.18。core 可用現有安裝。系統會依序查看 `B3D_BLENDER`、內建版本、PATH、Windows 常見安裝位置。明確指定路徑後即使程式不存在也不會改用別的版本。

```powershell
.\b3d.exe engine discover --json
.\b3d.exe engine doctor --json
```

使用外接版時，將下方路徑改成實際執行檔。環境變數只套用於這個終端及它啟動的程序。

```powershell
$env:B3D_BLENDER = 'D:\Blender 4.5\blender.exe'
.\b3d.exe engine doctor --json
```

`engine discover --path` 可以額外指定一個目錄或執行檔。它列出已知安裝位置與可用性，不改變選擇。要查詢工作空間已登錄的建置，使用 `engine list --workspace`。診斷時查看 `result.available` 與 `result.issues`，即使引擎缺失，診斷本身也能成功回傳。

## 先試用另一版，再退回

在一個新工作空間使用兩個不同的執行檔。以下範例假設已有可用的預設 Blender，另一版已解壓在指定位置。若不使用環境變數，直接在 full 目錄開一個新的終端即可使用內建版本。core 沒有預設引擎時也可以先登錄、驗證並啟用第一個版本，但此時還沒有可回退的舊版。

```powershell
$ws = Join-Path $HOME 'B3D 多版本示範'
.\b3d.exe workspace init Multi --path $ws --json
.\b3d.exe scene create --name Baseline --workspace $ws --json
$registered = .\b3d.exe engine register --workspace $ws --path 'D:\Blender 4.5.17' --json | ConvertFrom-Json
if (-not $registered.success) { throw $registered.error.message }
$id = $registered.result.build_id
.\b3d.exe engine test $id --suite smoke --workspace $ws --json
.\b3d.exe engine promote $id --channel stable --workspace $ws --json
.\b3d.exe scene create --name Candidate --workspace $ws --json
.\b3d.exe engine rollback --channel stable --workspace $ws --json
.\b3d.exe mesh cube --scene Candidate --name Block --size 2 --workspace $ws --json
.\b3d.exe scene create --name After --workspace $ws --json
.\b3d.exe engine history --workspace $ws --json
```

登錄不會改寫外接安裝，也不會直接切換。請確認每步 `success` 為真才繼續。回退後新場景 After 使用原本的版本，Candidate 仍會使用它建立時的版本。透過 `scene inspect --scene Candidate` 的 `source.engine` 查核識別碼與版本。也可以使用 [M4 的雙通道方式](M4_CHANNELS.md)。

## 搬移及外接安裝更新

- 一般外接版本按執行檔 SHA-256 鎖定。搬移後可透過 `engine register --path` 登錄相同檔案的新位置。已鎖定的版本若被移除或替換，診斷會報告原因；寫入前及引擎工作完成後也會核對身分。不同內容要重新驗證，不能沿用舊建置識別碼。
- M4 自訂建置必須保留成功建置的 `manifest.json` 以及旁邊的完整 `runtime`。用 `engine register --path 'D:\Builds\lane\manifest.json' --workspace $ws --json` 重新登錄。服務會比對執行檔、來源摘要及原本鎖定的相依，並要求新計算的建置識別碼與原清單一致。啟用包含道路功能的版本前須執行 `engine test $id --suite city-node`。
- 工作空間搬移不包含引擎或編譯工具。版本更換不會轉換或覆寫舊場景。如果原版缺少自訂節點，請保留舊檔並以原候選開啟，或依 M5 遷移指引建立新副本。

## 驗收範圍

本機 Windows 以兩個獨立的官方可攜安裝 4.5.17 與 4.5.18 驗證登錄、啟用門檻、切換、回退和既有場景續編。M4 的兩份成功建置清單也在新工作空間恢復相同識別碼。開發環境紀錄位於 `demo/m5/engines/report.json`。外接檔案中途被替換的驗收採用受控程序與真實 SQLite 交易，確認未發布場景。此項不表示任意第三方 Blender 附加元件皆相容。
