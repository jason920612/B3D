# Estuary 玩家指南

在港口接下任務，穿過倉庫取得保險絲，開車到燈塔恢復供電，最後返回港口。遊戲可以離線執行，不需要 Blender、Python、AI 服務或另開伺服器。

## 解壓與啟動

本機預覽版本為 `870b9c658df7ab636f1197eabf47f5701270bc79638a3dadf56866ff0ecc4a75`。解開離線套件後，八個產品包都在 `dist/B3D-M20-preview-870b9c65/`，只玩遊戲時只需解開對應的玩家包。

請將玩家包解壓到新的資料夾，保留執行檔旁的 `manifest.json`、`worlds`、`shaders` 等檔案。存檔另放在個人目錄，舊版與原進度可以繼續保留。

**Windows x64**　完整解壓 `b3d-player-windows-x64.zip`。雙擊 `b3d-player.exe` 即可進入海岸。要選其他場景，在包含執行檔的資料夾開啟 PowerShell，選一行執行。

```powershell
.\b3d-player.exe --list-worlds
.\b3d-player.exe --world lamp
.\b3d-player.exe --world gate
.\b3d-player.exe --world coast --dock --dock-view split
```

**Linux x64**　需要圖形桌面、SDL2 及相容的系統執行庫。在新的空目錄內解開 `b3d-player-linux-x64.tar.gz`，進入含 `b3d-player` 的目錄。若在 WSL 執行，請把存檔放在 Linux 家目錄。

```bash
./b3d-player --list-worlds
./b3d-player --world lamp
./b3d-player --world gate
./b3d-player --world coast --dock --dock-view split
```

若圖形驅動無法開啟遊戲，在啟動指令末尾加上 `--backend software`。Windows 也可選 `--backend d3d12` 或 `--backend vulkan`，Linux 可選 `--backend vulkan`。

## 從 Causeway 升級

**請為新版另選存檔路徑。** 即使兩版都叫 `gate` 或 `lamp`，新開一局再用 `--save` 指向舊版檔案，仍會覆寫那份進度。下方範例使用 `estuary-` 開頭的檔名。若該檔已存在，請先換成未使用的檔名。

這版保留海島任務及三個入口。塔門與路燈改用可攜編譯，世界版本已更新。網路模擬版本也已變更，請搭配同一版玩家與專服。請先保留舊版存檔，再用新的檔名另存進度。

## 選哪個世界

| 世界 | 可以看到的內容 |
|---|---|
| `coast` | 預設海岸，起點正前方是守塔人。加上 `--dock --dock-view split` 可體驗雨天碼頭與側視鏡頭。 |
| `lamp` | 守塔人帽簷左側、倉庫門旁有一盞亮起的黃銅燈籠。靠近可看清琥珀色燈罩。 |
| `gate` | 港口起點和 `coast` 相同。開車到燈塔後，才會看見帶三個鏤空窗的藍綠塔門、黃銅門框與兩盞壁燈。 |

三個世界共用海島維修任務。要切換世界，關閉視窗，再用另一個 `--world` 啟動。存檔及回放本身已記錄世界，使用 `--load` 或 `--replay` 時請省略 `--world`。

## 操作與通關

| 操作 | Windows | Linux |
|---|---|---|
| 行走、轉向、跳躍 | WASD、滑鼠、空白鍵 | WASD、滑鼠、空白鍵 |
| 互動、上下車、開門、維修 | E | E |
| 選擇對話或選單項目 | ↑ ↓ 或 W S，Enter 確認 | ↑ ↓ 或 W S，Enter 確認 |
| 前進、倒車、轉向、煞車 | W、S、A D、空白鍵 | W、S、A D、空白鍵 |
| 任務、背包、重試 | Q、I、R | J、I、R |
| 返回、取消維修 | C | Q |
| 暫停或繼續 | Esc | Esc |
| 快速存檔、讀檔 | F5、F9 | F5、F9 |

1. 面向守塔人按 **E**，選擇接下維修任務。右上角會顯示下一個目標與距離。
2. 朝倉庫走，按空白鍵跳過黃黑路障。等準星出現倉庫門提示，按 **E** 開門，再靠近保險絲按 **E** 拾取。雨天碼頭可從倉庫南側木柵的缺口繞進去。
3. 對準車輛按 **E** 上車，沿公路向燈塔前進。到塔前按住空白鍵停穩，再按 **E** 下車。若沒有下車空間，先移動車輛。
4. 沿階梯靠近塔門，等畫面顯示「E 燈塔門」再開門。`gate` 的門扇會消失，兩旁燈飾和門框留下。走向配電盤，對準後按 **E**，原地等約兩秒，直到燈塔亮起。
5. 回到車上，沿原路返港。車頭仍朝燈塔時可用 **S** 倒車。到達港口後煞停、下車，確認已返港並取得一次獎勵。

一般單機遊玩時，**F5 會更新目前世界的快速存檔**。`coast` 沿用原海岸進度，`lamp`、`gate` 各有自己的槽位。要保留舊進度，可用 `--save` 指定一個新的外部檔名。錄製回放時不能按 F9 讀檔。

## 直接到塔門試玩

想先看新門，可以讓內建玩家走到塔前，再從該處接手。請在玩家目錄逐行執行，確認家目錄中沒有同名存檔。

**Windows PowerShell**

```powershell
.\b3d-player.exe --world gate --headless --ticks 2495 --save "$HOME\estuary-gate-2495.json"
.\b3d-player.exe --load "$HOME\estuary-gate-2495.json"
```

**Linux**

```bash
./b3d-player --world gate --headless --ticks 2495 --save "$HOME/estuary-gate-2495.json"
./b3d-player --load "$HOME/estuary-gate-2495.json"
```

第一行刻意在任務完成前停止，會回傳結束碼 1 與 `policy.reason = tick_budget`。看到 `saved = true` 和 `tick = 2495` 再執行第二行。載入後塔門約在前方 4.3 公尺，繼續往前走到出現互動提示即可。

## 錄製與回放

下列指令讓內建玩家完成燈籠世界的任務，再開視窗重播同一條路線。請選用新的記錄檔名。

```powershell
.\b3d-player.exe --world lamp --headless --trace "$HOME\estuary-lamp.jsonl"
.\b3d-player.exe --replay "$HOME\estuary-lamp.jsonl"
```

Linux 使用 `./b3d-player` 和 `"$HOME/estuary-lamp.jsonl"`。沒有圖形桌面時，第二行加上 `--headless` 即可在終端機驗證回放。

## 給創作者和 AI

離線套件根目錄另有 `EDITOR.md` 和可直接使用的 `two_worlds.py`。編輯器範例會建立獨立的工作空間，遊戲本身無需執行這些步驟。
