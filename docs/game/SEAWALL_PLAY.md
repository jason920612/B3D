# Seawall　從雨天碼頭到燈塔

本機預覽版 `489a94d4f68161b2955fe2981eb862c316a78bfcdcd47730e653d7ea18f128c5`。尚未正式簽署或公開發行。

## 先玩一局

完整解開離線 ZIP，進入 `dist/B3D-M20-preview-489a94d4/`。單機遊玩只需下列一個玩家包。保留 `index.json` 與原封壓縮檔，將產品完整解至另一個新的可寫目錄。玩家可以離線執行，無須安裝 Blender、Python 或 AI 服務。

| 系統 | 玩家包與啟動方式 |
|---|---|
| Windows x64 | 解壓 `b3d-player-windows-x64.zip`，雙擊 `b3d-player.exe` 進入一般燈塔任務。 |
| Linux x64 | 在自己的家目錄下使用 `tar -xzf b3d-player-linux-x64.tar.gz` 保留可執行權限，進入玩家目錄執行 `./b3d-player`。需要相容的 SDL2、Vulkan 及系統執行庫。 |

要從雨天碼頭開始，在解開的玩家目錄使用以下命令。小視窗會從側面跟著守塔人、木柵和浮標。

Windows PowerShell

```powershell
.\b3d-player.exe --dock --dock-view split
```

Linux

```bash
./b3d-player --dock --dock-view split
```

1. 用滑鼠轉向、WASD 移動，空白鍵跳躍。面向守塔人，按 E 接下維修任務。
2. 走近倉庫南側木柵，穿過破口後沿走道往北。開倉門取得保險絲。若帆布擋住視線，留意互動提示和右上角的側視畫面。
3. 經過帆布、護舷和液槽，觀察浮標升起。上車後開往燈塔，空白鍵煞車，按 E 下車。
4. 登塔後對配電盤啟動維修，完成後回到港口。一般單機遊玩時可按 F5 快速存檔，按 F9 讀回。

## 讓 CLI 自動駕駛並重播

下列範例使用 Windows PowerShell。Linux 請把開頭的 `.\b3d-player.exe` 換成 `./b3d-player`。從可寫的私人目錄執行，為每次錄製選用新的檔名。

```powershell
.\b3d-player.exe --headless --dock --dock-measure --trace rainy.jsonl
.\b3d-player.exe --replay rainy.jsonl --dock-view split --particles 0
```

第一道命令會讓內建規則玩家完成任務並記下每一步。第二道命令以兩個視角回放，關閉破裂粉塵，保留木柵碰撞和任務進度。這版實測從第 262 步打開木柵缺口，到第 282 步穿過缺口，最後在第 5,602 步返港。沒有圖形桌面時可改用 `--headless --replay rainy.jsonl`。錄製檔包含初始狀態及天氣，重播時不再指定 `--dock`。

## 在另一平台接手進度

```powershell
.\b3d-player.exe --headless --dock --ticks 2800 --save drive.save
.\b3d-player.exe --headless --load drive.save
```

第一道命令刻意讓規則玩家在開車時停止，預期結束碼為 1。先確認輸出的 `saved` 為 `true` 且 `policy.reason` 為 `tick_budget`。保留原檔，只把 `drive.save` 複製到另一部使用同版玩家的機器，再執行第二道命令。想自己操作可省略第二道命令的 `--headless`。

## 多人與開發工具

多人遊戲請成組更新客戶端與專服。本版修正了步行角色重試檢查點時意外清除隊友駕駛權與車速的問題。本版網路模擬摘要以 `f7b6b483122920fb` 開頭。請先備份進度，各產品分開解壓，按包內 `QUICKSTART.txt` 操作。專用伺服器使用 server，原生模組開發使用 SDK，修改世界與透過 CLI 操作時使用 editor。

若要了解 AI 可讀取哪些來源，解開編輯器包，在編輯器目錄查詢結構。Windows 版範例如下。

```powershell
.\python\python.exe -B -s -E -X utf8 -m b3d schema game research source --json
```

Linux 使用 Python 3.11 以上，將命令開頭換成 `python3`。需要重編候選時，另取同版 `B3D-M19-authoring-489a94d4.zip`，核對可信摘要並保留原始編輯器包與索引。原生修改須另外授權建置和執行，實驗結果不會自行上線。

本機 Linux 驗收使用 WSL2，未涵蓋獨立 Linux 實體顯示卡。要在另一部機器記錄驗收結果，請參考離線包內的 `docs/game/M20_MACHINE.md` 和 `docs/game/M20_HOST.md`。
