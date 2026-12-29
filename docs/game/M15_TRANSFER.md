# M15　從小島移交到海岸公路

同一個[本機獨立伺服器](M15_START.md)管理來源小島、對照小島及海岸公路三個實例。管理員在來源呼叫 `game.net.transfer`，提供 `player_id`、`destination_instance_id`、`phase` 及 `options.idempotency_key`。玩家以獨立的 `b3d-client` 連線，不能管理這筆交易。來源和目的可以處於不同的模擬步。

## 執行驗收

在原始碼根目錄執行下列命令。建置需啟用 `world` 和 `play`。驗收程式在臨時工作區啟動伺服器，僅中斷由該次測試建立且程序識別與端點相符的伺服器。

```powershell
$build = '.runtime/m15-road/build'
.\scripts\build_game.ps1 -BuildDir $build -Headless -Modules assets,physics,network,play,world -Target b3d-game,b3d-server,b3d-client
python -B scripts/check_m15_transfer.py --game "$build/b3d-game.exe" --server "$build/b3d-server.exe" --client "$build/b3d-client.exe" --out .runtime/m15-road/transfer.json
```

[驗收程式](../../scripts/check_m15_transfer.py)另開空白工作區，由 `b3d-game` 呼叫 `game.world.plan` 和 `game.world.build`，以種子 7 建立 `coast` 的 `1,0` 格。逐位元計算格檔 SHA-256，對照交易中的格摘要、碰撞摘要、道路實體 ID 及路段生成鍵。另讀取碰撞盒，核對落腳點確實在實體路面的頂面。這項驗收限定內建公路配方，沒有涵蓋任意手工改線或跨伺服器移交。

## 提交與回復

1. 來源玩家在前三步依序領取鑰匙、與守塔人交談、接受任務。另排入一筆尚未執行的移動，並訂閱來源串流。公路已前進兩步。
2. `prepare` 後角色凍結，來源串流結束，先前排入的後續輸入遭拒。公路保留容量和落點，其他玩家不能占用該名額。同一冪等鍵改用其他玩家或目的實例會收到 `IDEMPOTENCY_CONFLICT`。
3. 中斷程序，再從原工作區啟動。核對回復點的檔案摘要、三個時鐘、任期和交易紀錄。以相同鍵重送 `prepare`，檢查原預留、來源玩家及鑰匙仍在，公路尚未取得玩家。
4. `commit` 後再次中斷，重啟後重送同鍵。檢查兩端各只有一次提交事件，且鑰匙沿用原拾取事件。在目的地啟用前嘗試再次移交會收到 `WAIT_TIMEOUT`。目的玩家取得基準後在下一步前進，再要求回到檢查點。舊任期輸入被拒絕，來源無法重新加入已移交的玩家。
5. 在另一次全新工作區的 `prepare` 中斷後改為 `abort`，確認玩家仍在來源、任務與鑰匙保留、公路釋放容量。兩次流程的對照島都前進至第 5、10 步，核對同一步的可見摘要。
6. 另以兩座島各自預留同一格的公路落點。取消第一份預留後，第二位玩家應依自己的預留落地。

報告中的 `epochs`、`checkpoints`、`prepared`、`committed` 和 `control` 可分別追查任期、回復點、預留、實體映射及對照島。此處測試在持久化邊界前後中斷伺服器程序，沒有模擬磁碟寫入途中斷電。

## Windows x64 實測

本機 TCP 回環的原始報告為 `.runtime/m20/transfer-windows.json`，SHA-256 為 `c993837c625526eeaeba5194858a14ad45217ae7590f4873adda2f346e2bf0ab`。每次重啟會更換任期，重跑時請比對下列觀察項目。

| 項目 | 實際結果 |
|---|---|
| 公路 | 另行建置的格檔 SHA-256 為 `47b34876e34303bb695073da3f7fc0b93c210a4e1b203263edeb96d0d497b4dc`，和兩個階段的預留紀錄相符。道路實體 `coast/1,0/arterial/coast` 的 `road/span-38` 涵蓋格內 x=124 至 134 m，落點為格內 [129, 32, 0] m。 |
| 兩次中斷 | 來源第 3 步、公路第 2 步、對照島第 5 步。經三個任期，交易維持同一 ID，`island/p1` 只映射到 `coast/p1`，兩端各有一筆提交事件，鑰匙沿用 `island/1/0`。 |
| 舊連線與命令 | 非管理員移交及被撤銷的來源串流均收到 `PERMISSION_DENIED`。序號 4 的預排移動在來源第 3 步以 `transfer` 結案拒絕。兩端以舊任期提交均收到 `REVISION_CONFLICT`。 |
| 目的地啟用 | 公路第 3 步從 x=385 移到約 385.067 m。第 4 步重試回到 x=385 m，仍持有鑰匙，任務仍為 `accepted`。 |
| 取消與隔離 | 中斷後取消時來源保留鑰匙與任務，公路接受另一位玩家。提交和取消兩條路線的對照島第 5、10 步摘要逐步一致。 |
| 兩份預留 | 兩位玩家先後預留 x=385 和 375 m。取消第一筆後第二人仍在 375 m 落地。 |

## Linux x64 與跨平台核對

[雙平台紀錄與駕駛移交時序](M15_TRANSFER.json)包含兩次獨立執行的報告內容及原始檔摘要。Linux 在同一開發機的 WSL2 執行。使用 Clang 21，從原生 Linux 檔案系統副本執行下列命令。選用無畫面的研究宿主以啟用 M12 烘焙，同時建立專服及玩家客戶端。

```sh
cmake -S game/linux -B build -G Ninja -DCMAKE_CXX_COMPILER=clang++ \
  -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DB3D_RESEARCH_HOST_ONLY=ON \
  -DB3D_MODULES=ON -DB3D_MODULE_LIST=assets,physics,play,world,network
cmake --build build -j 2 --target b3d-server b3d-client b3d-game
python3 -B scripts/check_m15_transfer.py --game build/b3d-game \
  --server build/b3d-server --client build/b3d-client --out transfer-linux.json
```

Linux 原始報告 `transfer-linux.json` 的 SHA-256 為 `ad8cde8ae0ff3736ed4efde4b1a755dd5ad7e206da4916e84410139d53e1addd`。兩平台各在本機回環完成驗收，沒有跨主機傳送。分區及其道路段、兩次預留與取消、所有權、控制島摘要、已結案輸入、抵達後移動和重試的角色狀態逐欄一致。任期和回復點摘要按各自程序記錄。

同版 Windows 另以 [M10 駕駛權驗收程式](../../scripts/m10_seat.py)的 `prepare` 和 `release(..., "transfer")` 驗證攜帶保險絲及駕駛權釋放。Alice 和 Bob 在各自世界第 130 步取得保險絲。Bob 移交到 Alice 的島嶼後，兩人皆持有一枚。第 308 步 Alice 在座，準備移交期間仍保留座位，提交後車位空出。第 309 步 Bob 取得駕駛權。這項回歸只重跑跨世界移交分支。
