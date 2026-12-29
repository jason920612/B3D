# M20-A07、A08　Foundry 至 Harborlight 的存檔與回退

Foundry `72725643` 的玩家可以升級至 Harborlight `6206af89`，用第 300 步的原始存檔完成燈塔任務，另存結局，再離線回退並重開舊進度。Windows x64 與同機 WSL2 Ubuntu x64 均已在全新安裝根各執行 20 筆命令。[實測摘要](M20_HARBORLIGHT_UPDATE.json)包含原始報告摘要、完整版本、兩端產品與進度的 SHA-256。兩版皆採 `island.save.2`，跨格式試驗另見[存檔遷移](M20_SAVE.md)。

## 實際換版內容

測試先核對兩版各八包，再將玩家的清單、程式和安裝器逐一比對。安裝、更新、查詢及回退全程使用 **Foundry 原封安裝器**。下表列出安裝後兩版各自隨附的程式摘要前 12 碼。

| 項目 | Windows | Linux |
|---|---|---|
| 玩家程式 | `7c8e1dcb6b43` → `423599c47cb2` | `727aa26965cb` → `996114d3b1e3` |
| 隨包安裝器 | `6be51f80d477` → `04aa47e4dc98` | 兩版同為 `27f24e973398` |
| 中斷後重試下載 | 3,672,740 位元組，1 區塊 | 4,797,206 位元組，2 區塊 |

兩平台的多人遊戲交握紀錄均顯示 `simulation_digest` 從 `1537ef1c` 開頭變成 `fb8615d3` 開頭。請成組更新客戶端與專服。這次只用本機的無視窗玩家續玩，舊存檔能載入不能證明舊版客戶端可連新版專服。

## 更新失敗與回退

1. 安裝 Foundry，在第 300 步、任務階段 `equipped` 時儲存。每次更新器結束即關閉回送 HTTPS 服務，離線檢查安裝狀態及存檔。
2. 以 1 位元組的下載預算測得 `RESOURCE_EXHAUSTED`，尚未請求玩家包。時間戳簽章不符時收到 `PERMISSION_DENIED`，未請求目標檔案。首區塊只傳 65,536 位元組即斷線，收到可重試的 `EXECUTION_FAILED`。三次失敗均保留原安裝狀態、玩家和進度。
3. 用同一冪等鍵重試，重新下載首個不完整區塊，兩端重用量均為零。升至 Harborlight 後以原檔完成任務，再另存第 5,207 步進度，重開新檔所得結局相同。
4. 保持離線，使用 `game.install.rollback` 在同一安裝根切回 Foundry。兩版仍通過清單核對。舊版重新載入第 300 步原檔後，原進度和新版進度均保留各自的摘要。

每端於三次失敗後、成功升級後及回退後各從原檔唯讀續玩一次。十次都在第 5,207 步返港，結局摘要均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。兩端用各自的存檔，未測跨平台互換存檔。

## 重現

在專案根目錄保留兩版的 `packages/`、Foundry 解壓目錄 `離線 測試/`、`dist/B3D-M20-updater-17b4d51a/` 及[測試依賴](../../scripts/requirements-m20-updater.txt)。下例呼叫[更新驗收腳本](../../scripts/m20_update_save_check.py)，另建新報告。實測原始資料為 `.runtime/m20/harborlight-upgrade-1/` 的 `update-save-windows.json` 和 `update-save-linux.json`。

```powershell
$options = @(
  '-B', 'scripts/m20_update_save_check.py', '--previous', 'foundry', '--current', 'harborlight',
  '--installer-source', 'previous', '--rollback',
  '--previous-index-sha256', '80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b',
  '--index-sha256', '36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d',
  '--bundle-manifest-sha256', '2947d7ee45d202e716eeac2ecd5af1088bfe3320bb7087f3be6030cdf1418924'
)
$dir = ".runtime/m20/harborlight-upgrade-$([guid]::NewGuid().ToString('N'))"
& .runtime/m20/tuf-venv/Scripts/python.exe @options --report "$dir/update-save-windows.json"
if ($LASTEXITCODE) { throw 'Windows update test failed' }
$linuxHome = (wsl.exe --exec printenv HOME).Trim()
wsl.exe --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" @options --report "$dir/update-save-linux.json"
if ($LASTEXITCODE) { throw 'Linux update test failed' }
```

測試僅連線至本機 TLS 1.3 服務，臨時 CA 只提供給更新器子程序。未修改系統信任庫或發行通道，未測公開更新服務、實體磁碟耗盡或斷電。
