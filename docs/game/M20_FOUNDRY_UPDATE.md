# M20-A07、A08　從 Breakwater 升級到 Foundry 再離線回退

Windows x64 和同機 WSL2 Ubuntu x64 都通過本機測試。[實測摘要](M20_FOUNDRY_UPDATE.json)保留索引、原封更新器、兩版玩家、安裝器、進度及原始報告的 SHA-256。每端各執行 20 筆命令，全程由 Breakwater 隨包安裝器負責安裝、升級、查詢和回退。兩版都使用 `island.save.2`，跨格式升級另見[舊存檔遷移](M20_SAVE.md)。

| 項目 | Windows | Linux |
|---|---|---|
| 玩家執行檔摘要前 12 碼 | `ab74f2ff8b60` → `7c8e1dcb6b43` | `c4fdd45664c4` → `727aa26965cb` |
| 中斷前已送出 | 65,536 位元組 | 65,536 位元組 |
| 重試下載 | 3,672,742 位元組，1 區塊 | 4,599,231 位元組，2 區塊 |
| 原始進度與另存進度 | 第 300 步與第 5,207 步 | 第 300 步與第 5,207 步 |
| 回退後核對通過的版本 | Breakwater、Foundry | Breakwater、Foundry |

## 同一安裝根的切換歷程

1. 用原封更新器安裝 Breakwater `0816f1cf`，實際完成 300 步後在 `equipped` 階段存檔。每次更新器結束後先關閉本機回送 HTTPS 服務，再查詢安裝狀態及離線續玩。
2. 把下載額度限制為 1 位元組，收到 `RESOURCE_EXHAUSTED`，未請求玩家包。測試倉的時間戳簽章不符時收到 `PERMISSION_DENIED`，未請求任何目標檔案。第一區塊傳輸中斷時收到可重試的 `EXECUTION_FAILED`。三次失敗後，安裝狀態檔、原生玩家及存檔摘要均與起始值相同。
3. 以相同參數和冪等鍵重試。更新器完整重取中斷區塊，切到 Foundry `72725643`，保留舊版。新版玩家讀取原檔完成任務，再次從原檔推進並另存新檔，重開新檔後結局一致。
4. 保持離線，以 `game.install.rollback` 指向仍在同一安裝根內的 Breakwater。查詢確認兩版均通過檔案核對，舊版能重開原檔。兩份進度在回退及舊版續玩後均未被改寫。

每端在三次失敗後、升級後及回退後各有一次從原檔出發的唯讀續玩。十次全部在第 5,207 步返港，結果摘要為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。兩平台測試使用各自的進度，未互換存檔。

## 重現

保留兩版的 `packages/`、Breakwater 的 `離線 測試/` 解壓目錄、`dist/B3D-M20-updater-17b4d51a/` 和[測試依賴](../../scripts/requirements-m20-updater.txt)。在專案根目錄執行[驗收腳本](../../scripts/m20_update_save_check.py)。以下範例沿用[前版測試環境](M20_BREAKWATER_UPDATE.md)，報告使用新目錄，原始紀錄位於 `.runtime/m20/foundry-upgrade-1/`。

```powershell
$options = @(
  '-B', 'scripts/m20_update_save_check.py', '--previous', 'breakwater', '--current', 'foundry',
  '--installer-source', 'previous', '--rollback',
  '--previous-index-sha256', '7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879',
  '--index-sha256', '80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b',
  '--bundle-manifest-sha256', '2947d7ee45d202e716eeac2ecd5af1088bfe3320bb7087f3be6030cdf1418924'
)
$dir = ".runtime/m20/foundry-upgrade-$([guid]::NewGuid().ToString('N'))"
& .runtime/m20/tuf-venv/Scripts/python.exe @options --report "$dir/update-save-windows.json"
if ($LASTEXITCODE) { throw 'Windows update test failed' }
$linuxHome = (wsl.exe --exec printenv HOME).Trim()
wsl.exe --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" @options --report "$dir/update-save-linux.json"
if ($LASTEXITCODE) { throw 'Linux update test failed' }
```

兩端只使用臨時測試信任根與本機 TLS 1.3 連線。臨時 CA 僅提供給更新器子程序。測試未修改系統信任庫或發布通道，未涵蓋外部發行服務、實體磁碟耗盡或斷電。
