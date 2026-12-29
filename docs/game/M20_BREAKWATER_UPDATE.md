# M20-A07　Tide 玩家升級到 Breakwater

Windows x64 與 WSL2 Linux x64 均通過。兩平台分別從 `dist/B3D-M20-updater-17b4d51a` 解出原封 `b3d-update`，全程指定 `.runtime/m20/tide/離線 測試/<platform>/player/b3d-install[.exe]`。安裝、升級及每次 `game.install.inspect` 都使用 **Tide 安裝器**。腳本先比對更新器清單和兩版索引的預期 SHA-256，再依清單核對封裝、執行檔和安裝器。安裝後比對兩版玩家及隨包安裝器與對應版本清單。

| 項目 | Windows | Linux |
|---|---|---|
| 實際執行的 Tide 安裝器 SHA-256 | `163de3830bd8818ea6306f19967a720583a23fb21bc6ed176777935be55c43ec` | `27f24e9733983bb0339c1dea225d4d4dfc0239f550f24d70f7b5b6b2ac8233d8` |
| Breakwater 隨包安裝器 SHA-256 | `0e4a8cf597830625417ec93cba6dfd95ff55ff9244716f026f621cc57603740d` | 與 Tide 相同 |
| 玩家執行檔 SHA-256 前 12 碼 | `dfc2f0352af7` → `ab74f2ff8b60` | `0e9460e90944` → `c4fdd45664c4` |
| 原存檔 SHA-256 | `fb046085f452acb9cb8ac8b6964d665f7ff91a682c0cfd979f039561ef3c4399` | `b2ba96a28f252b4bd832348cc0e1574cf8ef13ea7ba9eeb10df95ef5d3003ef0` |
| 重試下載 | 3,666,851 位元組，1 區塊 | 4,588,345 位元組，2 區塊 |
| 報告，位於 `.runtime/m20/breakwater/` | `update-save-windows.json` | `update-save-linux.json` |

## 失敗保護與續玩

每平台執行 15 筆命令，沿用同一安裝根、快取與回環 HTTPS 網址。先安裝 Tide，用原生玩家於第 300 步的 `equipped` 階段寫出 `island.save.2`。每次更新器結束後先關閉 HTTPS 服務，核對安裝狀態，再由目前版本載入原檔。

1. 預算限為 1 位元組，更新器在請求玩家封裝前回報 `RESOURCE_EXHAUSTED`。
2. timestamp 簽章無效時回報 `PERMISSION_DENIED`，未請求 targets 檔案。
3. 第一區塊只送出 65,536 位元組即斷線，回報可重試的 `EXECUTION_FAILED`。
4. 以相同參數及冪等鍵重試，重新下載不完整的區塊，成功切換到 Breakwater，保留已驗證的 Tide。

前三次失敗後，安裝狀態檔、玩家程式和存檔摘要均未變。兩端各三次 Tide 續玩與一次 Breakwater 續玩，八次全在第 5,207 步完成並返回，結局摘要均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。各次離線續玩前後原檔均未改寫。

## 重現

需保留兩版 packages、Tide 解壓目錄、原封更新器和[測試依賴](../../scripts/requirements-m20-updater.txt)。在專案根目錄執行，指定尚未使用的報告檔名。

```powershell
$options = @(
  'scripts/m20_update_save_check.py', '--previous', 'tide', '--current', 'breakwater',
  '--installer-source', 'previous',
  '--previous-index-sha256', 'c43d1da04fef8a678476fc35eb9b67efb9ffa805f0707160346fb0c47e4e8b9a',
  '--index-sha256', '7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879',
  '--bundle-manifest-sha256', '2947d7ee45d202e716eeac2ecd5af1088bfe3320bb7087f3be6030cdf1418924'
)
& .runtime/m20/tuf-venv/Scripts/python.exe @options --report .runtime/m20/breakwater/update-save-windows-new.json
$linuxHome = (wsl.exe --exec printenv HOME).Trim()
wsl.exe --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" @options --report .runtime/m20/breakwater/update-save-linux-new.json
```

Tide 發行識別碼為 `d3ff537ef259cd61ecab6623c287fc572545f8e863afe1ee6f9af5b98e4e5094`，Breakwater 為 `0816f1cf73d906201f0101b6bfb90083d90dbf819adab253546630b16a751147`。兩平台均使用本機 TLS 1.3 與短期測試簽章，只有更新器子程序使用臨時 CA。未修改系統信任庫，未測實體磁碟耗盡、外部正式倉庫或斷電。
