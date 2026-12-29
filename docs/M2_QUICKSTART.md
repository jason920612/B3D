# M2 雙城示範

讓兩座城市共用一款青綠色外牆。只改海港城的其中一棟，再讓另一個操作者從新的 CLI 程序接手，替隔壁建築換色。最後直接重開兩份原生場景，核對實際材質和共同資產版本。

## 執行

在 Windows PowerShell 進入原始碼目錄。需要 Python 3.11 以上和本機 Blender 4.5。設定方式見 [M1 快速開始](QUICKSTART.md)。

```powershell
Set-Location E:\BLENDER
.\b3d.cmd engine list --json
python scripts/m2_demo.py
```

執行前確認引擎的 `available` 為 `true`。腳本會建立全新的本機工作空間，首次輸出到 `demo/m2/journey`。再次執行會另建 `run-*` 子目錄。也可加上 `--output` 指定新的目錄。所有 CLI 操作都從獨立程序發起，流程不依賴對話、已開啟的 Blender 視窗或特定 AI。

## 觀察結果

| 檔案 | 可以看到的差異 |
|---|---|
| `before.png` | 海港城 500 位居民、五棟建築。第二棟使用共用青綠外牆 |
| `preview.png`、`harbor.blend` | 第二棟由資產實例覆寫為金黃，第三棟由協作者改為玫瑰紅 |
| `orchard.png`、`orchard.blend` | 果園城 400 位居民、四棟建築。第二棟仍是同一版本的青綠外牆 |
| `report.json` | 批次結果、兩個版本的檔案摘要、操作者變更、重開兩份場景讀取的外牆色值 |

腳本使用 [批次執行](M2_BATCH.md) 在同一交易發布兩個已各自規劃的世界。接著以 [資產綁定](M2_ASSETS.md) 共用固定材質，將海港城的第二棟單獨覆寫。第二棟仍指向共同資產和固定版本。沒有綁定資產的第三棟可透過 [共同編輯](M2_COLLAB.md) 修改。

## 另一個終端如何接手

以下範例讀取第一次示範。若腳本回報不同的輸出目錄，調整第一行。以既有報告查詢當時的批次，避免再次提交舊計畫。

```powershell
$out = 'E:\BLENDER\demo\m2\journey'
$ws = Join-Path $out 'workspace'
$report = Get-Content (Join-Path $out 'report.json') -Raw -Encoding UTF8 | ConvertFrom-Json
.\b3d.cmd task get $report.batch.task_id --workspace $ws --json
.\b3d.cmd world list --workspace $ws --json
.\b3d.cmd asset inspect quayside --workspace $ws --json
.\b3d.cmd collab status --scene harbor_main --workspace $ws --json
```

批次報告記錄最初兩個世界的版本。後續資產操作會產生新版本，協作修改還要看 `collab status`。已交付的預覽與原生檔是當時的快照。再次修改後使用以下命令取得新的輸出位置。

```powershell
.\b3d.cmd collab export --scene harbor_main --workspace $ws --json
```

若要在本機視窗中操作，可執行 `.\b3d.cmd collab open --scene harbor_main --actor designer --workspace $ws --json`。這會開啟屬於該工作階段的可編輯副本。直接開啟輸出的 `harbor.blend` 適合查看交付成果，不會連接工作空間。
