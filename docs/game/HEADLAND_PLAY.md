# Headland　海岸公路與燈塔

這是本機預覽版 `9a53572771c1e8e9768a794152fed574702f5ee969bc853613c409c80dc4c660`，尚未正式簽署或公開發行。

## 進入遊戲

完整解開離線 ZIP，進入 `dist/B3D-M20-preview-9a535727/`。單機遊玩只需要一份 player 壓縮檔。請保留原封壓縮檔及 `index.json`，把玩家包完整解到另一個可寫的新目錄。地圖已編入玩家，在本機即可離線遊玩，無須安裝 Blender、Python 或 AI 服務。

| 系統 | 一般天氣 | 雨天碼頭與側視鏡頭 |
|---|---|---|
| Windows x64 | 解開 `b3d-player-windows-x64.zip`，雙擊 `b3d-player.exe`。 | 在玩家目錄執行 `.\b3d-player.exe --dock --dock-view split`。 |
| Linux x64 | 在家目錄下執行 `tar -xzf b3d-player-linux-x64.tar.gz`，進入玩家目錄執行 `./b3d-player`。 | 執行 `./b3d-player --dock --dock-view split`。 |

Linux 需要相容的 SDL2、Vulkan 及系統執行庫。建議把遊戲進度留在私人目錄。WSL 請將進度放在 Linux 檔案系統內。

## 從港口到燈塔再返回

1. **接下維修任務**　滑鼠轉向，WASD 移動。面向守塔人按 E，選擇接下維修。
2. **找到保險絲**　一般天氣走正面，按空白鍵跳過黃黑路障。雨天碼頭可往倉庫南側靠近木柵，從破口穿過，沿走道向北。對準倉門按 E，再靠近保險絲拾取。帆布遮擋時可看右上角的側視鏡頭和互動提示。
3. **開車經過海岸街區**　雨天可先觀察護舷和浮標。面向車輛按 E 上車。W 前進，S 倒車，A、D 轉向。沿公路開往燈塔，約在半程的左側能看到街區，第一棟是藍色外牆。公路長 600 公尺，行駛時留在路面上。
4. **點亮燈塔**　在塔前按空白鍵煞車，停妥後按 E 下車。若兩側沒有下車空間，請調整停車位置。沿三級階梯登塔，開門後面向配電盤按 E，等待兩秒完成維修。按 C 可中斷。
5. **返回港口**　回到車上，可按 S 沿原路倒車。回到港口後停車並下車才算返港。一般單機遊玩時可按 F5 快速存檔，按 F9 讀回。

**想近看街區**　可以在第一棟藍色街屋附近停車，車速降到每秒 0.5 公尺以下再下車。角色無法直接走穿護欄，請面向藍牆按空白鍵跳過護欄，回到公路時也要跳回來。進城探索不會替代點亮燈塔的任務。

## 用 CLI 跑完整條路線

以下以 Windows PowerShell 示範。在 Linux 改用 `./b3d-player`。從可寫的玩家目錄執行，請為每次錄製選擇新檔名。

```powershell
.\b3d-player.exe --capabilities
.\b3d-player.exe --headless --dock --dock-measure --trace rainy.jsonl
.\b3d-player.exe --replay rainy.jsonl --dock-view split --particles 0
```

第一道命令列出功能及地圖識別資料。本版的 `island.content_sha256` 以 `e3f438c2f8c1de12` 開頭。第二道命令由內建規則玩家自動完成雨天任務並錄下輸入。第三道命令用主畫面和側視鏡頭重播，關閉木柵破裂的粉塵顯示。回放已帶有初始狀態和天氣，請勿再加 `--dock`。沒有圖形桌面時，使用 `--headless --replay rainy.jsonl`。

本次自動試玩在第 262 步打開木柵缺口，第 1,655 步經過第一棟藍色街屋，第 3,182 步完成修復，第 5,602 步返港。若要在 Windows 使用 D3D12 回放並擷取完整塔身，可以用以下命令。圖片存到首次繪出的第 2,500 步或其後一幀，回放會繼續到結束。請用新的圖片檔名。

```powershell
.\b3d-player.exe --backend d3d12 --replay rainy.jsonl --dock-view split --particles 0 --capture tower.bmp --capture-tick 2500
```

## 換平台接手

```powershell
.\b3d-player.exe --headless --dock --ticks 2800 --save drive.save
.\b3d-player.exe --headless --load drive.save
```

第一道命令會讓規則玩家在前往燈塔的車上停止。預期結束碼為 1，請核對 `saved=true` 和 `policy.reason=tick_budget`。保留原檔，將 `drive.save` 的副本交給另一平台的同版玩家，再執行第二道命令繼續任務。若要自己駕駛，省略第二道命令的 `--headless`。同樣可以把 `rainy.jsonl` 的副本交給同版玩家回放。

## 多人與 AI 開發

本版網路模擬摘要以 `eeadc21db4539d1a` 開頭。請成組更新客戶端與專服，更新前先備份進度。server 提供專用伺服器，SDK 提供原生模組開發工具，editor 可用來編輯世界及操作遊戲 CLI。各產品分開解壓，依包內的 `QUICKSTART.txt` 操作。

從編輯器目錄查詢 AI 可讀取的來源和參數。Windows PowerShell 使用下列命令，Linux 使用 Python 3.11 以上，將開頭換成 `python3`。

```powershell
.\python\python.exe -B -s -E -X utf8 -m b3d schema game research source --json
```

要重編候選時，另取同版本的 `B3D-M19-authoring-9a535727.zip` 並核對可信摘要。保留原始編輯器包和索引，依研究套件內的說明建立新目錄。修改原生程式後需另行授權建置與執行，實驗結果不會自行上線。

本機 Linux 驗收使用 WSL2，未涵蓋獨立 Linux 實體顯示卡。其他主機的環境與試玩紀錄方式請見離線包內的 `docs/game/M20_MACHINE.md` 和 `docs/game/M20_HOST.md`。
