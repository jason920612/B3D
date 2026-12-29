# Inlet 玩家指南

在港口接下任務，穿過倉庫取得保險絲，開車到燈塔恢復供電，最後返回港口。遊戲可以離線執行，不需要 Blender、Python、AI 服務或另開伺服器。

## 解壓與啟動

本機預覽版本為 `c24046637c2ae33eb7b86cd5ce55851536e23fe595943c786764d65eb330d41e`。解開離線套件後，八個產品包都在 `dist/B3D-M20-preview-c2404663/`，只玩遊戲時只需解開對應的玩家包。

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

## 從 Estuary 或更早版本續玩

**想保留原進度，就用新檔名。** Inlet 保護不同世界或不同修訂的進度。同一份世界修訂仍可正常覆寫，新開一局也可能把舊進度改回起點。請勿以產品版本名稱判斷兩份存檔一定會被隔開。

| 從 Estuary 換到 Inlet | 兩版世界修訂的前八碼 | Inlet 新局寫入 Estuary 的有效存檔 |
|---|---|---|
| `coast` | `f107a685` → `9faec83f` | 修訂不同，拒絕覆寫。要接續舊進度請用 `--load`。 |
| `gate` | 兩版都是 `61516b3f` | 同修訂，可覆寫。要保留原檔，請另選路徑。 |
| `lamp` | 兩版都是 `e71e4cc8` | 同修訂，可覆寫。要保留原檔，請另選路徑。 |

- 想從新版世界開始，請用 `--world gate`、`--world lamp` 或 `--world coast`。存入已有進度的路徑時，若存檔格式、模擬世界、內容摘要或封裝世界的來源、名稱、修訂不同，Inlet 會保留原檔。對可讀但不相符的存檔，CLI 回傳結束碼 2 和 `REVISION_CONFLICT`。請換新檔名。
- 想繼續舊局，請用 `--load` 指定舊檔，省略 `--world`。玩家會沿用舊檔內的世界內容與修訂。搭配 `--save` 另存後仍是舊世界的進度，並未套用新版地圖。即使在新版玩家中操作，若輸出仍指向同修訂的舊檔，原進度也會被更新。
- **回退到 Estuary 時仍有覆寫風險。** 舊玩家未加入此項保護，同名世界的不同修訂仍可能互相覆寫。請保留備份，為舊版另選檔名。切換版本前也請讓多人客戶端和伺服器使用同一版。

例如要從家目錄的 `estuary-gate-2495.json` 續玩，並把結果放進尚不存在的 `inlet-continued.json`，可在玩家目錄執行下列命令。請先確認舊檔名稱符合實際情況。

```powershell
.\b3d-player.exe --load "$HOME\estuary-gate-2495.json" --save "$HOME\inlet-continued.json"
```

```bash
./b3d-player --load "$HOME/estuary-gate-2495.json" --save "$HOME/inlet-continued.json"
```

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

## 快速存檔與讀檔

本包三個世界及外部內容都會按世界內容與修訂分開快速槽。未指定 `--save` 時，**F5 更新對應槽位，F9 讀取同一槽位**。同修訂只有一個快速槽。檔名為綁定資料的 SHA-256 加上 `.json`，預設目錄如下。

| 平台 | 快速存檔目錄 |
|---|---|
| Windows | `%LOCALAPPDATA%\B3D\Island\island.save.2\worlds\revisions` |
| Linux | `$XDG_DATA_HOME/b3d/island/island.save.2/worlds/revisions/`，若未設定 `XDG_DATA_HOME`，起點改用 `$HOME/.local/share/` |

只有新槽不存在時，F9 才會尋找舊槽，且必須與目前世界綁定一致。若要打開其他修訂，請改用 `--load` 明確指定檔案。單獨使用 `--load` 不會把輸入檔名設成快速槽。若指定 `--save`，F5、F9 都使用這個檔案，正常結束時也會寫入。錄製回放時不能按 F9。

## 直接到塔門試玩

想先看塔門，可以讓內建玩家走到塔前，再從該處接手。請先確認家目錄中沒有同名存檔，再回到玩家目錄操作。

**Windows PowerShell**

```powershell
.\b3d-player.exe --world gate --headless --ticks 2495 --save "$HOME\inlet-gate-2495.json"
.\b3d-player.exe --load "$HOME\inlet-gate-2495.json"
```

**Linux**

```bash
./b3d-player --world gate --headless --ticks 2495 --save "$HOME/inlet-gate-2495.json"
./b3d-player --load "$HOME/inlet-gate-2495.json"
```

請逐行執行，Linux 若啟用了 `set -e`，請先在另一個互動式終端機操作。第一行刻意在任務完成前停止，會回傳結束碼 1 與 `policy.reason = tick_budget`。看到 `saved = true` 和 `tick = 2495` 再執行第二行。載入後塔門約在前方 4.3 公尺，繼續往前走到出現互動提示即可。

若只需驗證存檔，可以把第二行改成下列無視窗版本，讓內建玩家接手直到返港。請依平台選一行執行，不會另存或更新輸入檔。

```powershell
.\b3d-player.exe --load "$HOME\inlet-gate-2495.json" --headless
```

```bash
./b3d-player --load "$HOME/inlet-gate-2495.json" --headless
```

## 錄製與回放

下列指令讓內建玩家完成燈籠世界的任務，再開視窗重播同一條路線。請選用新的記錄檔名。

```powershell
.\b3d-player.exe --world lamp --headless --trace "$HOME\inlet-lamp.jsonl"
.\b3d-player.exe --replay "$HOME\inlet-lamp.jsonl"
```

```bash
./b3d-player --world lamp --headless --trace "$HOME/inlet-lamp.jsonl"
./b3d-player --replay "$HOME/inlet-lamp.jsonl"
```

沒有圖形桌面時，請在第二行末尾加上 `--headless`。比對兩次輸出的 `digest`，兩者應相同，回放另有 `replayed=true`。

## 本版驗證結果

Windows x64 和 WSL2 Ubuntu x64 的原封玩家分別以無視窗模式執行。塔門存檔在第 2,495 步建立，目標距離約 4.32 公尺，讀回後在第 5,207 步返港。燈籠世界的錄製與回放都在第 5,207 步完成，兩平台的終態摘要都是 `5852581368c222ac93ceb3db11dbb1d02e50e7a7b8fe9b1488e6e01540f1cd95`。

## 給創作者和 AI

離線套件根目錄另有 `EDITOR.md` 和可直接使用的 `two_worlds.py`。編輯器範例會建立獨立的工作空間，遊戲本身無需執行這些步驟。
