# 同一專服上的多世界訂閱

本機開發版用兩個平台各自的編輯器啟動專服。三座島同時訂閱，玩家名稱都為 `p1`。只有 `island0` 在第 1 步收到互動。第 3 步將它存檔並關閉，兩座其餘島嶼繼續推進至第 6 步，確認兩者均無輸入裁決。最後兩座島都完成存檔後，專服才結束。

[原始結果](M20_EDITOR_WORLDS.json)保留每座島每一步的可見狀態摘要。Windows 及同一部電腦的 WSL2 各有 15 筆，逐筆相同。這是加入即時串流的開發版，尚未含新版海島。結果不涵蓋跨實機連線、長時間負載或無上限並行。

## 從編輯器重跑

在含 `game.net.stream` 和同版專服的編輯器上執行[檢查程式](../../scripts/m20_editor_worlds.py)。把 `editor` 換成解開的編輯器目錄。工具每次建立暫存工作區，透過共用 CLI 開啟和關閉實例，不改動既有專案。Linux 請使用可建立私有鎖檔的本機檔案系統。

```powershell
& ./editor/python/python.exe -I -B scripts/m20_editor_worlds.py ./editor --worlds 3 --output windows.json
```

```bash
python3 -I -B scripts/m20_editor_worlds.py ./editor --worlds 3 --output linux.json
```

每個世界有一份獨立連線與任期，訂閱期間各佔用一個 CLI 行程。工具在所有訂閱就緒後才批次推進。若任一世界缺步、接收摘要與專服不符、最終快照不同或停止邊界不符，檢查失敗。參數 `--worlds` 至少為 2，需依機器與專服容量選擇。
