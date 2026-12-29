# M4 · 通道、建置鎖與回退

通道是單一工作空間的新工作預設值。一般場景在第一次建立時鎖定建置。原有場景的編輯、重開、拍攝與匯出仍使用原版。城市在規劃時固定引擎，背景程序、已開啟的 GUI 及已啟動的渲染均不隨通道變更中途換版。

## 查看候選

在 PowerShell 中進入專案根目錄，將工作空間路徑和候選識別碼換成實際值。候選須由該工作空間的 engine build 產生。原版取自本機受信任的 Blender 安裝或 B3D_BLENDER 指定的執行檔。

```powershell
$ws = '.\my-workspace'
.\b3d.cmd engine list --workspace $ws --json
$baseline = (.\b3d.cmd engine inspect stable --workspace $ws --json | ConvertFrom-Json).result.build_id
$candidate = 'sha256:替換為完整的建置識別碼'
.\b3d.cmd engine inspect $candidate --workspace $ws --json
.\b3d.cmd engine test $candidate --suite city-node --workspace $ws --json
```

建置識別包含編譯類型、執行檔摘要、來源摘要及建置流程列出的相依檔案摘要。完整編譯的 release 和以原版副本部署的 extension 各自有獨立建置識別。官方基準沿用 M1 的執行檔摘要。引擎檔案由本機管理，工作空間攜出不會分發可執行檔或替另一台電腦啟用通道。

一般 release 至少須通過 smoke。含有道路節點的 release 和道路擴充須通過 city-node，驗證其實際功能。只接受最近登錄的合格報告。先前成功但後續驗收失敗時不可重新啟用。指定的測試適用於這一份建置，不可跨版本沿用。

## 試用、切換及回退

下列操作先用獨立的 preview 通道試用。預設 stable 不受影響。在新 PowerShell 終端操作可避免改動其他終端的環境。

```powershell
.\b3d.cmd engine promote $candidate --channel preview --actor qa --workspace $ws --json
$env:B3D_CHANNEL = 'preview'
.\b3d.cmd scene create --name PreviewScene --workspace $ws --json
$env:B3D_CHANNEL = 'stable'
.\b3d.cmd engine promote $candidate --channel stable --expected $baseline --actor qa --workspace $ws --json
.\b3d.cmd engine history --channel stable --workspace $ws --json
.\b3d.cmd engine rollback --channel stable --to $baseline --expected $candidate --actor qa --workspace $ws --json
```

可透過 B3D_CHANNEL 指定已建立的通道名稱或 official。未設定時為 stable。尚未啟用的 stable 解析成官方基準。engine promote、engine history 和 engine rollback 的寫入或查詢目標由 --channel 決定，省略一律採 stable。--expected 只允許目前通道仍指向該建置時切換。--actor 為追溯用標籤，不會授予額外權限。

回退必須指向該通道曾經使用的版本。省略 --to 時採上一次切換前的建置。切換與工作空間版本事件在同一 SQLite 交易提交。歷史記錄含前後建置、操作者、通道、驗證紀錄和對應版本。回退不轉換或覆蓋場景，不刪除原始安裝與候選。

## 故障處理與限制

若鎖定建置、擴充或受檢相依檔案遺失、摘要不符，即停止該工作。可對照歷史重新取得該版原件，或改以可用的通道建立新場景。不要把資料庫或候選目錄視作執行不可信軟體的隔離環境。只在受信任的本機工作空間內啟動編譯、測試及引擎。

單元驗收使用 `python -m unittest tests.test_forge_channel tests.test_forge_channel_pin`。涵蓋驗證門檻、並行版本條件、工作空間及通道隔離、檔案變動、已排程城市、協作視窗和一般場景的版本鎖。實機切換結果以各次示範的獨立報告為準。
