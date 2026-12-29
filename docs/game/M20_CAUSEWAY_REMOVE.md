# M20-A08　移除 Causeway 後的進度和共用塊

Windows x64 與同機 WSL2 Ubuntu x64 均完成跨格式及同格式兩條升級路線。四組共 12 個獨立玩家安裝根、86 次命令。四次都實際刪除指定的 Causeway 版本目錄，保留另外兩個版本副本、玩家存檔及共用塊。[驗收摘要](M20_CAUSEWAY_REMOVE.json)列出版本、檔案摘要、引用清單及移除結果。兩平台的終態均在第 5,207 步返港，玩法摘要為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。

## 雙份進度

| 來源 | Causeway `b9b07bbf` 讀檔和另存 | 切回舊版後 |
|---|---|---|
| graphics `4611d0e3` | 從真實 `island.save.1` 第 1,400 步，執行 `--migrate-save` 建立 `island.save.2` 副本，核對未推進時間。讀取副本，推進 400 步並另存 | 舊版能載入原檔。讀取新版進度時回報 `REVISION_CONFLICT`，沒有改寫它 |
| Headland `9a535727` | 讀取 `island.save.2` 第 1,400 步，推進到第 1,800 步並另存 | 原檔及新進度都能讀取，兩份進度各自的 SHA-256 保持不變 |

另用 Causeway 的 `lamp` 世界存下第 12 步。移除並重新組裝後，以第三個安裝根讀回至第 15 步，世界識別仍為 `lamp`。每個存檔都放在安裝根以外，未使用使用者原有的遊戲目錄。

## 安裝根與引用

1. A 先安裝舊版、建立進度，再升級至 Causeway。B 使用同一個私人快取，僅安裝 Causeway。此時新版塊有 A、B 兩份引用。
2. A 存在兩版時，直接移除現行版本被拒絕，錯誤為 `REVISION_CONFLICT`。先切回舊版，讀回舊進度，再以 `game.install.remove` 移除 A 的 Causeway。移除結果為 `removed` 和 `verified_unreferenced`，已確認原版本目錄不存在。B 的安裝路徑及狀態檔摘要沒有改變。
3. 暫時移開本次快取中的完整 Causeway 壓縮檔及解壓來源，只保留塊和信任資料。用同一快取安裝 C，確認重組包摘要與原版相同。Windows 從 1 塊重組 4,083,204 位元組，Linux 從 2 塊重組 5,976,174 位元組。兩端都重新驗證中繼資料，產品內容下載量為零。
4. 停止測試倉後，A 用第 1,400 步舊檔、B 和 C 各用第 1,800 步新版進度完成遊戲。所有原始、轉換及另存檔案均與各自的保留摘要一致。

這裡的引用是用安裝器 `inspect` 已驗證的版本與兩份索引分塊表交叉計算，按實體塊逐一核對大小及 SHA-256。它只反映三個測試根，沒有掃描其他安裝，也沒有回收無引用塊。這次測試使用本機回送 HTTP、短期 TUF 金鑰、可攜更新器和 Causeway 包內的正式安裝器。為驗證真實塊重用，初裝選用完整分塊下載。[選配差分更新](M20_CAUSEWAY_DELTA.md)另有實測。

## 重現

從工作樹根目錄執行，需具備[更新器建置環境](M20_UPDATER_BUILD.md)的驗收依賴及以下本機資料。相對根目錄預設是 `.runtime/m20`，可用 `--m20-root` 指定替代位置。

* `graphics/packages`、`headland/packages`、`causeway/packages` 三組原始索引及封裝。
* `causeway/離線 測試/<平台>/player` 的原封解壓內容。
* `delta-portable-5190ee4c/archives` 的可攜更新器、清單及摘要。

原批次為 `a08`，兩份原始報告放在 `causeway-remove`。不重新安裝時，可執行 `.runtime/m20/tuf-venv/Scripts/python.exe -B scripts/check_m20_causeway_remove.py --batch a08 --summarize`，核對原始報告和摘要。以下命令使用新批次，不覆蓋既有測量。

```powershell
$batch = 'a08-' + [guid]::NewGuid().ToString('N')
$python = '.runtime/m20/tuf-venv/Scripts/python.exe'
$linuxHome = (wsl -d Ubuntu --exec printenv HOME).Trim()
$test = 'scripts/check_m20_causeway_remove.py'
& $python -B $test --batch $batch
if ($LASTEXITCODE) { throw 'Windows removal failed' }
wsl -d Ubuntu --exec "$linuxHome/.cache/b3d/updater-beacon/bin/python" -B $test --batch $batch
if ($LASTEXITCODE) { throw 'Linux removal failed' }
& $python -B $test --batch $batch --summarize --write --summary ".runtime/m20/causeway-remove/$batch.json"
```
