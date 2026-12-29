# M20-A07、A08　從 Harborlight 升級到 Seawall

Windows x64 與同機 WSL2 Ubuntu x64 已各自從 Harborlight `6206af89` 安裝、升級至 Seawall `489a94d4`，再離線回退。兩端的原始進度都能接續，回退後第 300 步的原始存檔與第 5,207 步的新版存檔都保留原摘要。這次兩版都使用 `island.save.2`。跨格式升級另見[存檔遷移](M20_SAVE.md)。

## 兩版差異

本次重新核對兩個版本的全部八包，並比對原封、解壓與安裝後的玩家檔案。兩端都實際換了玩家程式，安裝器在各自平台上逐位元相同。整個流程使用 Harborlight 的安裝器。下表為檔案 SHA-256 的前 12 碼，[實測摘要](M20_SEAWALL_UPDATE.json)保留完整值、兩版索引、更新器及原始報告的摘要。

| 核對項目 | Windows | Linux |
|---|---|---|
| 玩家程式 | `423599c47cb2` → `0cf1da4b9ad7` | `996114d3b1e3` → `76d8e51a0c83` |
| 隨包安裝器，兩版相同 | `04aa47e4dc98` | `27f24e973398` |
| 重試下載 | 3,709,074 位元組，1 區塊 | 4,835,361 位元組，2 區塊 |

多人遊戲須成組更新客戶端和專服。兩平台的連線建置紀錄都顯示 `simulation_digest` 由 `fb8615d3` 開頭變成 `f7b6b483` 開頭。離線續玩只驗證本機存檔，未驗證混用兩版連線程式。

## 失敗保護與續玩

每平台使用新安裝根，各執行 20 筆指令。原生玩家在第 300 步、任務階段 `equipped` 時存檔。每次更新器結束後先停止回送 HTTPS 服務，再查詢安裝狀態並讀取原始存檔。

| 操作 | 兩端結果 |
|---|---|
| 限制下載預算為 1 位元組 | 回覆 `RESOURCE_EXHAUSTED`，未請求玩家包 |
| 提供簽章不符的時間戳 | 回覆 `PERMISSION_DENIED`，未請求目標檔案 |
| 首個區塊傳輸 65,536 位元組後中斷 | 回覆可重試的 `EXECUTION_FAILED`。三次失敗後，安裝狀態、原始玩家及存檔摘要都未改變 |
| 重送完全相同的更新命令與冪等鍵 | 重新下載不完整區塊，重用量為零，切換至 Seawall。新版由原檔另存完成進度，重開新檔的結局一致 |
| 使用 `game.install.rollback` 離線回退 | 同一安裝根切回 Harborlight，兩版都能通過清單核對。舊版重開原檔後，兩份進度都沒有被改寫 |

三次失敗、重試成功及回退後，各從原檔唯讀續玩一次。兩端共十次均在第 5,207 步完成返港，結局摘要為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。每端使用自己的原始進度，未測跨平台互換檔案。

## 重現

在專案根目錄保留兩版的 `packages/`、Harborlight 的 `離線 測試/` 解壓目錄、`dist/B3D-M20-updater-17b4d51a/` 和[測試依賴](../../scripts/requirements-m20-updater.txt)。以下[驗收腳本](../../scripts/m20_update_save_check.py)只在本機以臨時測試信任根和 TLS 1.3 服務更新。原始結果在 `.runtime/m20/seawall-upgrade-1/` 的 `update-save-windows.json`、`update-save-linux.json`。新一輪使用不同報告目錄。

```powershell
$options = @(
  '-B', 'scripts/m20_update_save_check.py', '--previous', 'harborlight', '--current', 'seawall',
  '--installer-source', 'previous', '--rollback',
  '--previous-index-sha256', '36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d',
  '--index-sha256', 'd702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923',
  '--bundle-manifest-sha256', '2947d7ee45d202e716eeac2ecd5af1088bfe3320bb7087f3be6030cdf1418924'
)
$dir = ".runtime/m20/seawall-upgrade-$([guid]::NewGuid().ToString('N'))"
& .runtime/m20/tuf-venv/Scripts/python.exe @options --report "$dir/update-save-windows.json"
if ($LASTEXITCODE) { throw 'Windows update test failed' }
$linuxHome = (wsl.exe --exec printenv HOME).Trim()
wsl.exe --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" @options --report "$dir/update-save-linux.json"
if ($LASTEXITCODE) { throw 'Linux update test failed' }
```

臨時 CA 只提供給更新器子程序。本次未修改系統信任庫或發行通道，未測公開更新服務、實體磁碟耗盡或斷電。
