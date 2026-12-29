# M20-A08 雙安裝根共用快取

本機驗收使用[獨立更新器](M20_UPDATE.md)、原生[安裝工具](M20_INSTALL.md)與兩版已封裝的玩家和編輯器。每個平台共用一個下載快取，玩家及編輯器各有甲、乙兩個安裝根。全部操作由 CLI 執行。

## 實驗

1. 先比對[更新器交付摘要](M20_UPDATE_RESULTS.json)、[安裝器與候選資料](M20_PREVIEW.json)和兩份索引。從交付壓縮檔解開更新器。只對測試子程序提供回環 HTTPS 測試憑證。
2. 甲根先安裝 `67d3b968`，再升級到 `17b4d51a`。分別把兩種產品的新版重組包及解壓來源移出測試快取。保留驗證過的區塊與信任資料。
3. 在空白乙根安裝新版。確認重新取得時間戳，更新器回報 `mode=cache`，實際伺服器日誌沒有新增產品包請求。對重組包逐一核對 SHA-256，再關閉測試倉。
4. 由乙根玩家產生第 300 步存檔。以兩筆多目標請求讓甲根玩家與編輯器一同回退，再移除甲根的新版。確認新版實體目錄已消失，乙根狀態檔與安裝位置未變。乙根玩家讀取原存檔繼續至返港，編輯器可查詢 `schema game.editor.open`。再次核對存檔沒有改寫。

## 驗收結果

Windows x64 與同機 WSL2 Ubuntu x64 各完成 14 次 CLI 呼叫。兩端乙根的產品包下載量均為零，玩家都在第 5,207 步返港，任務摘要與[預覽紀錄](M20_PREVIEW.json)相同。

| 平台 | 乙根玩家重用位元組 | 乙根編輯器重用位元組 | 快取區塊數 | 引用數，回退前 → 回退後 → 移除後 |
|---|---:|---:|---:|---|
| Windows | 3,479,657 | 19,762,084 | 12 | 18 → 18 → 12 |
| Linux | 3,966,428 | 3,811,863 | 4 | 6 → 6 → 4 |

下表列出區塊 SHA-256 的前 12 碼。舊版始終只有甲根引用，新版起初由甲、乙兩根引用，移除後僅剩乙根。

| 產品 | 舊版 `67d3b968` | 新版 `17b4d51a` |
|---|---|---|
| Windows 玩家 | `cf0f9910c99d` | `d45276f4c502` |
| Windows 編輯器 | `e207133ba77e` `1bc2e1f70ff4` `ffab2fa3fccd` `7316911e9609` `137c1703bc6b` | `670898422ec3` `3144e177b90c` `e20b379f122b` `4871fb8b2fb3` `99eb0eb19c05` |
| Linux 玩家 | `f5c5ece3444f` | `dadc41618be9` |
| Linux 編輯器 | `b89bd2de01e7` | `16610b871e51` |

本機報告位於 `.runtime/m20/shared/`。原始報告含臨時路徑、時間及測試 CA，重跑後摘要會改變。

| 報告 | SHA-256 |
|---|---|
| `probe-windows.json` | `f86432116951ed4398e25f7a437380dd8168153e975153e43f84c1369d575908` |
| `probe-linux.json` | `78598100f7600feec17a4e365e45e1030e72baafadaab0b9c9dc6a92d05839a8` |

## 如何核對引用

報告的 `references.before`、`references.rollback` 和 `references.after` 按區塊 SHA-256 列出目標、完整版本與封裝內偏移。每次均從 `game.install.inspect` 的實際版本和已驗證清單摘要對回索引，檢查快取每個區塊的大小、內容摘要及集合。回退保留兩版，移除只扣去甲根新版的引用。

這是從已安裝版本推得的封裝來源關係。程式執行時使用獨立安裝檔，不依賴下載快取。測試不證明存在自動回收、全系統引用計數或跨使用者快取。區塊重組仍需線上驗證索引，離線驗收限本機安裝、回退、移除、讀檔及啟動。編輯器僅驗證 CLI 進入點。

## 重驗

使用已安裝測試相依套件的 Windows 與 Linux Python，分別在專案根執行。Linux 暫存目錄需位於 Linux 本機檔案系統。報告必須指定新檔。測試資料由系統暫存目錄自動清理。

```text
python -B scripts/check_m20_shared_cache.py --report .runtime/m20/shared/recheck-windows.json
python3 -B scripts/check_m20_shared_cache.py --report .runtime/m20/shared/recheck-linux.json
```

本機需保留 `.runtime/m20/{graphics,harbor,beacon}/packages` 供 [TUF 測試倉](../../scripts/m20_tuf_fixture.py)取用、`.runtime/m20/beacon/離線 測試/<平台>/player` 中的安裝器，以及 `dist/B3D-M20-updater-17b4d51a` 中對應平台的更新器包。測試環境建置見[更新器建置](M20_UPDATER_BUILD.md)。
