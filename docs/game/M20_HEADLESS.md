# M20 獨立權威伺服器

建置伺服器與同版命令列客戶端時，使用獨立輸出目錄並指定 `B3D_SERVER_ONLY=ON`。這個選項鎖定 assets、physics、play、world、animation、npc、advanced、effects、network，停用渲染、島嶼播放器、音訊混音與裝置輸出、動畫 D3D11 頂點比對及編輯器。一般建置的 `-Headless` 只關閉 M7 渲染，仍可建置帶視窗的玩家程式。

`b3d-server --schema` 和 `b3d-client --schema` 分別列出可呼叫的操作。透過 `--root <資料目錄> --request` 從標準輸入接收一筆 JSON。管理員由伺服器啟停、推進和檢查多個世界，客戶端只可操作自己的連線。使用相同原始碼與權威模組建置兩端，避免設備或介面專用功能改變模擬摘要。

## Windows x64

在專案根目錄的 PowerShell 執行，使用 MSVC x64、Ninja 和 CMake 3.25 以上版本。Python 僅供下列驗收腳本使用。

```powershell
& .\scripts\build_game.ps1 -EnvironmentOnly
$build = '.runtime/headless20/win'
cmake -S game -B $build -G Ninja -DB3D_SERVER_ONLY=ON -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER:FILEPATH="$((Get-Command cl.exe).Source)"
cmake --build $build --parallel 1
python scripts/check_m20_headless.py $build --handshake "$build/handshake.json"
```

## Linux x86-64

使用支援 C++23 的工具鏈、Ninja、CMake、OpenSSL 3 開發檔，驗收需 Python 和 binutils。原生 Linux 與 WSL 都可在專案根目錄執行。無須安裝 SDL2 或設定顯示伺服器。

```sh
build=/tmp/b3d-headless20-linux
cmake -S game/linux -B "$build" -G Ninja -DB3D_SERVER_ONLY=ON -DCMAKE_CXX_COMPILER=clang++ -DCMAKE_BUILD_TYPE=Release
cmake --build "$build" --parallel 1
python3 scripts/check_m20_headless.py "$build" --handshake "$build/handshake.json"
```

## 雙城模擬與最佳化建置

含 M14 城市模組的新版伺服器能從本機標準輸入執行 `game.crowd.simulate`。可由 `b3d-server --schema` 查詢。以下一筆請求送入 `b3d-server --root <獨立目錄> --request`，會以 2 個工作執行緒模擬兩座各 1 萬名 NPC 的城市。每次請求建立新的模擬，不修改連線世界。客戶端沒有這項操作。

```json
{"protocol":"1.0","request_id":"coast-check","operation":"game.crowd.simulate","targets":["coast-a","coast-b"],"parameters":{"ticks":13,"workers":2,"seed":42}}
```

重建時使用全新輸出目錄，避免沿用先前的最佳化快取。檢查 `compile_commands.json` 中的 `network/module.cpp`、`npc/city.cpp`、`play/session.cpp` 和 `play/bot.cpp`。Windows Release 使用 `/O2 /Ob2 /DNDEBUG /fp:strict`，Linux Release 使用 `-O3 -DNDEBUG -fno-fast-math -ffp-contract=off`。以 `ninja -C <目錄> -t deps` 確認兩端納入 `network/streams.hpp`。重跑上述腳本時加上 `--city`，即可一併檢查雙城結果和客戶端拒絕。

Harbor 當時的本機建置分別放在 `.runtime/headless20-city/win` 和 `/tmp/b3d-headless20-release-city`，Linux 的兩個執行檔另複製到 `.runtime/headless20-city/linux`。兩端均通過上述雙城檢查，每城 tick 13 的近、中、遠更新次數分別為 500、1,800、9,000，移動 13,000 次，任務為 `accepted`。兩端角色摘要相同，預設交握六欄也一致，`simulation_digest` 為 `44db2fabd0f322a5aa90e3aac09e4f7a80fa8c37e7722fe24ebea2f02e5a96a2`。本次記錄建置條件與產物雜湊，尚未以兩次獨立乾淨建置驗證位元組完全一致。

Linux 的 `quest_lod_cpu_ns` 以 `CLOCK_THREAD_CPUTIME_ID` 累加各城市執行任務和 LOD 更新的 CPU 奈秒，位於 `result` 層，不計入各城的重播摘要。此數字不包含規劃、轉向和移動，也不是 Windows 的硬體週期數。此次取樣為 9,588,986 ns，僅供確認計時功能。兩端報告與核對資料在 `.runtime/headless20-city/` 的 `win-report.json`、`linux-report.json` 和 `release-check.json`。

## M20-A02 驗收範圍

腳本將兩個執行檔複製至空白暫存目錄，以 `dumpbin /dependents` 或 `readelf -d` 比對直接依賴允許清單，移除顯示及 PulseAudio 環境變數後啟動。擷取預設世界交握，再建立含動態剛體、NPC 與碼頭模擬的對照世界。先拒絕錯版摘要，讓同版玩家撿鑰匙、與守塔員對話及接任務。確認另一個世界仍在 tick 0，再只推進對照世界到 tick 4，檢查浮球位置、守衛與碼頭狀態，以及任務世界保持原狀。

`--handshake` 指定的檔案只保存預設世界的交握。兩平台資料均須由各自執行檔實測取得，可交由 [本地候選](M20_LOCAL.md) 流程的 `scripts/m20_refresh.py` 以 `--windows-network` 和 `--linux-network` 讀取。每個目錄需有該平台的 b3d-server、b3d-client 和 handshake.json。只部署 server 執行檔即可啟動服務，建置時產生的 counter 示範外掛並非服務的執行期依賴。

單平台腳本檢查本機回環和服務依賴。下列發行包驗證另用 `cross_m15.py` 測四種連線組合。

## 八包解壓後的 M20-A02 驗證

Beacon 本機候選 `17b4d51a1b7a5f2178ea390d7e80e369f1bf8f33bd3a8f33aae17f1ca42219b3` 的 `simulation_digest` 為 `688490fdd6cbbe4420ddd1994d94a9cd66f4b85ca00dbfbf6e38746540d4c67d`。在 Windows 10.0.26200 和 WSL2 Linux 6.18.33.1 上通過下列四組。測試使用 player 包的 b3d-client 和 server 包的 b3d-server。每個伺服器各啟動兩個世界，原生客戶端先加入並移動一個 tick，再換另一平台加入。四次錯版交握均於接受玩家輸入前回傳 `REVISION_CONFLICT`。正確版本的輸入均回報 `applied`，對照世界始終在 tick 0 且沒有玩家。

| 客戶端 | 伺服器 | 已套用輸入的 tick | 傳輸 |
|---|---|---|---|
| Windows | Windows | 1 | 本機 TCP 回環 |
| Linux | Windows | 2 | WSL 標準輸入輸出橋接兩側 TCP 回環 |
| Linux | Linux | 1 | 本機 TCP 回環 |
| Windows | Linux | 2 | WSL 標準輸入輸出橋接兩側 TCP 回環 |

四組連線共記錄 32 筆操作。另外分別用兩端的解壓檔重跑任務、物理和雙城檢查。兩份雙城明細逐欄相同，每座 1 萬人，各推進 13 步、移動 13,000 次並接下任務。Linux 包內實測的 `quest_lod_cpu_ns` 為 16,891,855 ns。比對兩次單平台檢查、四組連線記錄和發行索引，六欄交握完全相同，四個執行檔在兩種檢查中的 SHA-256 均一致。這是同一實體主機上的橋接測試，尚未驗證跨主機直連或無 GPU 實機。

從專案根目錄執行，第一行僅設定 `dumpbin` 所需的開發環境，不會編譯程式。

```powershell
& .\scripts\build_game.ps1 -EnvironmentOnly
$path = '.runtime/m20/beacon/離線 測試'
$out = '.runtime/m20/beacon/evidence'
python scripts/cross_m15.py --windows "$path/windows-x64" --linux "$path/linux-x64" --out "$out/headless-cross.json"
python scripts/check_m20_headless.py "$path/windows-x64" --city > "$out/headless-windows.json"
wsl.exe --exec python3 scripts/check_m20_headless.py "$path/linux-x64" --city > "$out/headless-linux.json"
```

## Beacon 解壓檔的單平台驗證紀錄

本次使用上節解壓的 Windows MSVC 19.44 Release 和 WSL Ubuntu Clang 21.1.8 Release 執行檔，未重新編譯。兩端均回報錯版 `REVISION_CONFLICT`、任務 `accepted`、兩世界 tick 分別為 3、4，對照世界包含 `harbor_guard`、兩個浮球及 tick 4 的碼頭效果。

| 平台 | 伺服器 SHA-256 | 直接依賴 |
|---|---|---|
| Windows | `2c53127eb22c1c77bbe985c2e4f148ebbd62dca2376da712175bf654e085c367` | ADVAPI32、bcrypt、KERNEL32、WS2_32 |
| Linux | `63b8f450cba6ef54e924db1603d331f853393d5e57db9cafa6cc166a25062a10` | libc.so.6、libcrypto.so.3、libgcc_s.so.1、libm.so.6、libstdc++.so.6 |

腳本也在步進後透過 Windows PowerShell 的 `Get-Process` 或 Linux 的 `/proc/<pid>/maps` 擷取服務當時載入的模組。兩次取樣均未見視窗、渲染或音訊後端。取樣無法排除其他時刻短暫載入的模組。
