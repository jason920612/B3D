# Jetty 獨立編輯器開發預覽

將整包解開，保留隱藏目錄。以下命令從解壓目錄執行。也可以把入口換成絕對路徑，在自己的專案目錄裡操作。

## Windows x64

```powershell
.\b3d.exe capabilities --json
.\b3d.exe schema game.asset.compile --json
.\editor\python\python.exe -I -B -X utf8 .\two_worlds.py
```

雙擊 `editor/b3d-editor.exe` 可開啟編輯器。Windows 包已附 Python。

## Linux x64

需要 Python 3.11 以上、Tk、原生宿主所需的系統函式庫及可執行權限。開啟視窗時需要圖形環境。

```bash
./b3d capabilities --json
./b3d schema game.asset.compile --json
python3 -I -B -X utf8 ./two_worlds.py
```

執行 `./editor/b3d-editor` 可開啟編輯器。

## 讓下一個 AI 接手

`two_worlds.py` 在暫存區建立新工作空間，匯入路燈和塔門，以一個批次、兩個工作者編譯 `quay-light` 和 `hill-entry`。程式再以新程序讀回兩份清單並核對。兩個世界只包含各自的靜態模型。範例不會開啟遊戲或改動附帶的模型。

從標準輸出 JSON 保存 `workspace`、`branch` 及各世界的 `manifest_digest`。要長期保留成果，請將工作空間備份到持久儲存區。若要換成自己的任務，先查 `schema`。單一 JSON 請求使用 `execute --stdin --json`，多筆獨立請求則每行一筆，用 `execute --stream --json`。以回應的 `request_id` 配對。

Linux 引擎採用 `7d9f157`，Windows 採用 `1d2f1b2`，另含 Windows 著色器編譯路徑修正。兩端均附 `2c30fda` 的創作 CLI 啟動器。NPC 選用的 `clearance.v1` 評分器只支援同建置重播。請勿混用不同平台的回復點。本包未簽署，僅供本機開發。
