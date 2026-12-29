# Harborlight　燈塔小島與 AI 開發

本機預覽版 `6206af897bf7758bf2f1b6be723a57b9d811b0f23f84f7a068117a7c3355bb6a`。未正式簽署或公開發行。

## 選擇產品

每個平台各有四個獨立壓縮檔。單機遊玩只需要 player。要開多人伺服器用 server，開發原生模組用 sdk，修改場景或讓 AI 透過 CLI 操作用 editor。各產品分開解壓，保留原封壓縮檔及 `index.json` 供複驗。

## 開始遊玩

1. 先完整解開離線 ZIP。進入 `dist/B3D-M20-preview-6206af89/`。
2. 選擇自己的平台，把玩家包完整解到獨立、可寫的新目錄。Windows 使用 `b3d-player-windows-x64.zip`。Linux 使用 `tar -xzf b3d-player-linux-x64.tar.gz`，需保留可執行權限。WSL 請使用 Linux 家目錄下的私人目錄。
3. 從解開的玩家目錄啟動。Windows 可直接開 `b3d-player.exe` 進入一般燈塔任務。雨天碼頭使用下面的命令。離線遊玩不需要 Blender 或模型服務。

Windows PowerShell

```powershell
.\b3d-player.exe --dock --dock-view split
```

Linux

```bash
./b3d-player --dock --dock-view split
```

面向守塔人按 E 接下維修任務。滑鼠轉向，WASD 移動，空白鍵跳躍。靠近倉庫南側的木柵，穿過破口，往北開門取保險絲。靠近帆布、護舷與浮標，等浮標升起再開車。車上用空白鍵煞車，按 E 下車。登上燈塔，對著配電盤啟動維修，再返回港口。

## 讓 CLI 完成一局，再看回放

為每局選用新的追蹤檔名。第一道命令會讓內建規則玩家跑完整條路線並輸出 JSON。第二道命令重播同一局，用主畫面和右上角的側視鏡頭觀察，將粉塵數量設為零。重播已經包含天氣與初始狀態，請勿再加 `--dock`。Linux 使用 `./b3d-player` 代替 PowerShell 的執行檔路徑。

```powershell
.\b3d-player.exe --headless --dock --dock-measure --trace rainy.jsonl
.\b3d-player.exe --replay rainy.jsonl --dock-view split --particles 0
```

玩家能力由 `--capabilities` 列出。可把 `--dock-view split` 換成 `--dock-view side` 只看側視，或省略它只看玩家鏡頭。Windows D3D12 的日照陰影可在一般燈塔任務中選用 `--backend d3d12 --sun-shadows auto`。

## 開發與多人遊戲

專服、SDK 及編輯器另有各自的壓縮檔。每個產品解到不同目錄，按照包內的 `QUICKSTART.txt` 操作。多人遊戲請成組更新客戶端與專服。本版模擬摘要以 `fb8615d373514c6c` 開頭，與前版 Foundry 不同。安裝及更新前請保存自己的遊戲進度。

## 已知限制

這是本機預覽。多人共用車輛時，請避免在隊友駕駛期間重試檢查點。此版仍沿用前版的重試邏輯，可能清空其他人的駕駛權和車速。碰撞、駕駛權及照明的後續開發變更尚未納入這份包。

本機 Linux 測試使用 WSL2。能在軟體 Vulkan 裝置上完成任務，無法據此推論實體 Linux 顯示卡的相容性或效能。若要在另一台電腦記錄環境及測試，請先看離線包內的 `docs/game/M20_MACHINE.md` 和 `docs/game/M20_HOST.md`。

## 讓 AI 讀取開發能力

Windows 版編輯器列出 126 個遊戲操作。封裝和切換通道的六個 `game.release.*` 操作僅在具發行能力的開發環境提供。解開本平台的編輯器包，從編輯器目錄執行以下唯讀命令。它會列出研究操作的參數與回覆格式。只想玩遊戲時可略過這一步。

Windows PowerShell

```powershell
.\python\python.exe -B -s -E -X utf8 -m b3d schema game research source --json
```

Linux 使用具備 Python 3.11 以上版本的環境。

```bash
python3 -B -s -E -X utf8 -m b3d schema game research source --json
```

若要讓 AI 自行提議原生修改並重編，保留本版 `index.json` 和編輯器壓縮檔，另取同版本的 `B3D-M19-authoring-6206af89.zip`。研究工具與原始碼獨立交付。先核對可信摘要，再依研究套件內的操作說明建立新目錄。原生修改須經核准才可建置或執行，通過本機測試不會自動上線。
