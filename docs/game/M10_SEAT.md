# M10-A03　兩位玩家競逐同一輛車

[網路試驗](../../scripts/m10_seat.py)把 [M10 的座位交易](M10.md)與 [M15 的輸入裁決](M15.md)放在同一條流程。Windows x64 的專服與客戶端分成不同原生程序，使用本機回送。測試先建立兩個實例，兩名參賽者都能合法上車。所有操作都經公開 CLI 執行，沒有預填駕駛者、座標或任務進度。

## 重現

可用 [Foundry](FOUNDRY_PLAY.md) 的 Windows 玩家和專服包重現原始問題。各包解到不同目錄，以下範例假設它們分別在 `player` 與 `server` 下。先用一般燈塔任務產生動作軌。只取第 1 步至上車前的按鍵，沒有沿用單機角色狀態。

```powershell
$run = '.runtime/m10/seat-example'
New-Item -ItemType Directory -Path $run -ErrorAction Stop | Out-Null
.\player\b3d-player.exe --headless --seed 42 --trace "$run/island.jsonl"
if ($LASTEXITCODE) { throw 'trace failed' }
python -B scripts/m10_seat.py --server server/b3d-server.exe --client player/b3d-client.exe --trace "$run/island.jsonl" --output "$run/foundry" --reproduce-foundry
```

`--reproduce-foundry` 只供對照舊版，要求精確重現非駕駛玩家重試導致的錯誤。驗收修正後的專服與客戶端時，省略該旗標。必須成組重編網路雙端。程式會拒絕覆寫輸出目錄。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$build = "$run/build"
cmake -S game -B $build -G Ninja "-DCMAKE_CXX_COMPILER=$((Get-Command cl.exe).Source)" -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DB3D_PORTABLE_RELEASE=ON -DB3D_SERVER_ONLY=ON
if ($LASTEXITCODE) { throw 'configure failed' }
cmake --build $build --parallel 1 --target b3d-server b3d-client
if ($LASTEXITCODE) { throw 'build failed' }
python -B scripts/m10_seat.py --server "$build/b3d-server.exe" --client "$build/b3d-client.exe" --trace "$run/island.jsonl" --output "$run/fixed"
```

## 檢查點與裁決

1. 在 `island` 及 `inland` 各由協助者取得出生點的鑰匙，避免其優先攔截守塔人互動。協助者離線。Alice 與 Bob 在各自的世界接取任務、越過護欄、開倉庫門，第 130 步各合法取得當地唯一的保險絲。
2. 經 `game.net.transfer` 把 Bob 移到 Alice 的世界，保留已結案序號。Bob 從目的地出生點重走，Alice 在另一端等待。第 307 步兩人都處於 `equipped`，各有一枚保險絲，位置分別為 x = −3.7133 m 及 −2.8074 m。兩人的視線均能命中同一輛車，駕駛席空著。
3. 停止專服。每個分支從未改動的權威檢查點啟動全新專服，重新加入並送出下一筆輸入。正、逆送達都先後將兩人的 `input_seq=307`、`target_tick=308` 排入佇列，裁決前後各重送原輸入，核對沒有額外事件。回放分支均先由 Bob 重新加入，Alice 仍先獲裁決。
4. 同步檢查玩家駕駛狀態、專服共享座位、每筆輸入的事件鍵、庫存與冷卻。伺服器回覆 `applied` 代表該步處理了輸入，最終是否取得座位由 `interaction.resolved` 決定。另由 Bob 單獨申請，排除他根本不具資格的可能。

## 實測結果

[兩輪摘要](M10_SEAT.json)記錄 Foundry 原封網路雙端及隔離修正的各自結果。修正輪採 Harborlight 開發快照的 361 個引擎檔案，只改 `game/play/quest.cpp`，MSVC 以 Release、`B3D_SERVER_ONLY` 和 `B3D_PORTABLE_RELEASE` 重編。每輪執行 676 次客戶端及 54 次管理 CLI。部署時必須同時更換專服與客戶端，兩者的模擬摘要會受玩法來源變更影響。

| 案例 | 結果 |
|---|---|
| 同步入座與反向送達 | 兩輪的 `island/308/0` 都為 Alice 的 `success / entered`，`island/308/1` 為 Bob 的 `rejected / seat_occupied`。前後狀態、完整事件和序號收據在兩種順序間完全相同。 |
| Bob 單獨申請 | Bob 在第 308 步入座。同一輛車在單人和競逐分支的前進速度相同，步行者反向油門沒有影響。 |
| 步行者重試 | 原包第 309 步的共享駕駛變空，車速歸零。修正後仍是 Alice 駕駛，x 軸車速為 0.0835421888 m/s，車輛控制資料和未重試的對照完全相同。Bob 已回到自身檢查點。 |
| 駕駛重試 | 第 309 步駕駛回到檢查點並讓座，第 310 步 Bob 接手。 |
| 駕駛離線 | 第 607 步仍保留座位，第 608 步經過 300 步保留期後釋放。第 609 步 Bob 上車，前駕駛重連後第 610 步仍由 Bob 駕駛。 |
| 駕駛轉出 | 第 308 步 `prepare` 保留座位，`commit` 後來源空出、目的地沒有自動取得車輛。第 309 步 Bob 上車。 |

另用修正輪相同的 `b3d_core.lib` 連結並執行[單機任務回歸](../../tests/test_m10_quest.cpp)，包含牆後拾取、出口阻塞、行駛中下車、修復打斷、半途還原及重送。劇情在第 5,209 步返港，僅一份獎勵、剩餘保險絲零枚。可接續上列建置執行。

```powershell
cl.exe /nologo /std:c++latest /MT /O2 /utf-8 /EHsc /fp:strict /DNOMINMAX /DWIN32_LEAN_AND_MEAN /Igame /Igame/src /Igame/vendor "/I$build/generated" "/Fo$run/quest-regression.obj" "/Fe$run/quest-regression.exe" tests/test_m10_quest.cpp "$build/b3d_core.lib" "$build/b3d_graph_lua.lib" bcrypt.lib advapi32.lib ws2_32.lib psapi.lib
if ($LASTEXITCODE) { throw 'quest regression compile failed' }
& "$run/quest-regression.exe"
if ($LASTEXITCODE) { throw 'quest regression failed' }
```

## 原版缺陷與適用範圍

Foundry 的正向與反向送達都只准許 Alice 上車。當步行中的 Bob 重試檢查點時，原版停車程序一併清空其他人的座位和車速。此時 Alice 仍標為駕駛，共享座位卻變成空白。使用舊版時，請避免在其他人駕車時重試檢查點。

本測試只驗證同一權威專服內的競逐與釋放。兩個獨立世界本來各有自己的保險絲。沒有測試兩人同時提交修復、跨世界道具所有權重綁或真實跨主機的封包延遲。原始請求和回覆在每次輸出下的 `*/commands.json`，僅在私有試驗目錄保存。重播分支共用該輪自己的 `base/network/checkpoint.json`。各輪都建立新的連線，因此檔案摘要能辨識該輪，不能用於判定不同輪次的玩法是否相同。
