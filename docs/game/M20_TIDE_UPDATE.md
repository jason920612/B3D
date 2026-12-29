# M20-A07　Beacon 玩家升級到 Tide

Windows x64 與 WSL2 Linux x64 均以 `dist/B3D-M20-updater-17b4d51a` 內的原封更新器通過 HTTPS 升級。兩平台分別用已安裝的 Beacon 玩家在第 300 步保存 `island.save.2`，當時已取得保險絲，任務階段為 `equipped`。Tide 直接讀取同一份原檔並完成任務。兩端更新前後玩家程式的 SHA-256 均有變化，原進度檔維持逐位元相同。

| 驗證項目 | Windows | Linux |
|---|---|---|
| 原始存檔 SHA-256 | `f3311b1acc785b1c4d5fb98af44cb12b184d45a6b40d6538b2e03c02969cbea8` | `e9a6bcb178848c71f783761ed5de061f7ca53d49cc86c6d42357daac8c1dec44` |
| 玩家 SHA-256 前 12 碼 | `2d2c9cd19a0c` → `dfc2f0352af7` | `2da6f0b1cb03` → `0e9460e90944` |
| 成功重試下載位元組 | 3,503,032 | 3,998,723 |
| 報告，位於 `.runtime/m20/tide/` | `update-save-windows.json` | `update-save-linux.json` |

## 升級失敗與重試

每平台實際執行 15 筆命令，在同一個安裝根、快取和網址測試。每次關閉 HTTPS 服務後，透過 `game.install.inspect` 驗證全部已裝版本，再從目前指標的安裝目錄讀取原始存檔續玩。

1. 將傳輸預算設為 1 位元組，更新器在下載玩家包前回報 `RESOURCE_EXHAUSTED`。
2. 提供簽署後遭改動的 timestamp，更新器回報 `PERMISSION_DENIED`，未請求 targets 內的檔案。
3. 服務僅送出玩家包的 65,536 位元組便關閉連線，更新器回報可重試的 `EXECUTION_FAILED`。
4. 使用相同參數及冪等鍵重試。玩家包只有一個區塊，更新器重新下載完整區塊，安裝 Tide 並保留 Beacon。

前三案均未改動 `.b3d-install/state.json`、原玩家或原存檔。各平台由 Beacon 重開三次，成功更新後由 Tide 重開一次，八次都在第 5,207 步返港，終態摘要均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。證據中的 `commands`、`http`、`initial` 和 `outcomes` 分別列出實際命令與回覆、傳輸、初始狀態及續玩前後摘要。

## 重現

先備妥已驗證的本機封裝、原生安裝器和[測試依賴](../../scripts/requirements-m20-updater.txt)。腳本只在私人暫存目錄解開原封更新器並執行。從專案根目錄使用尚未建立的報告檔名。省略版本參數仍沿用 [graphics 升級到 Beacon](M20_UPDATE_SAVE.md) 的舊預設。

```powershell
$pin = 'c43d1da04fef8a678476fc35eb9b67efb9ffa805f0707160346fb0c47e4e8b9a'
& .runtime/m20/tuf-venv/Scripts/python.exe scripts/m20_update_save_check.py --previous beacon --current tide --index-sha256 $pin --report .runtime/m20/tide/update-save-windows-new.json
$linuxHome = (wsl.exe --exec printenv HOME).Trim()
wsl.exe --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" scripts/m20_update_save_check.py --previous beacon --current tide --index-sha256 $pin --report .runtime/m20/tide/update-save-linux-new.json
```

- Beacon 發行識別碼為 `17b4d51a1b7a5f2178ea390d7e80e369f1bf8f33bd3a8f33aae17f1ca42219b3`。
- Tide 發行識別碼為 `d3ff537ef259cd61ecab6623c287fc572545f8e863afe1ee6f9af5b98e4e5094`。上方 `$pin` 比對 `.runtime/m20/tide/packages/index.json` 的完整檔案摘要。

此輪為本機回環 TLS 1.3，使用短期測試簽章，僅更新器子程序信任臨時 CA。未更動系統信任庫。容量案例採用預算限制，未測實體磁碟耗盡、外部正式倉庫或斷電。
