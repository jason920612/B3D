# Breakwater　雨天碼頭

本機預覽版 `0816f1cf73d906201f0101b6bfb90083d90dbf819adab253546630b16a751147`。未正式簽署或公開發行。

## 開始遊玩

1. 先完整解開離線 ZIP。進入 `dist/B3D-M20-preview-0816f1cf/`。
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

專服、SDK 及編輯器另有各自的壓縮檔。每個產品解到不同目錄，按照包內的 `QUICKSTART.txt` 操作。多人遊戲請使用這一版的客戶端與專服，舊版相容性不能由存檔能否開啟推定。安裝及更新前請保存自己的遊戲進度。
