# M15-A06　雙世界執行緒排程對照

## Tide 原封 Windows 專服與玩家端

**本機三輪各自符合 16.67 ms 的 p99 目標。** 測試使用 `d3ff537e` 原封專服與玩家包內的原生用戶端。只對測試子程序設定 `B3D_NET_TICK_BOOST=1`、`B3D_CITY_TICK_BOOST=0`。專服未啟用這個選項時仍沿用系統預設排程。[時序摘要](M15_TIDE_TIMING.json)附來源與包摘要、兩個世界的分布、工作者紀錄、收發量、計時器及環境。

遵守[量測規格](VALIDATION.md)，每輪使用新程序和空白資料根，重設兩個世界與固定路線。每個世界 64 個動態剛體、8 個玩家及 NPC，兩世界同相 60 Hz，16 個本機 TCP 客戶端每三步核對一次快照。每輪暖機 1,800 步、量測 7,200 步。每個世界的時間從工作開始算起，合併時間另包含排定時間到開始工作的延遲。p99 取第 7,128 筆，以下單位為 ms。

| 輪次 | 合併 p50 | 合併 p95 | 合併 p99 | 最大值 | 超時步數 | 最長連續超時 | 世界 A / B p99 | 專服記憶體峰值 B |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| 1 | 2.179 | 3.704 | 9.346 | 28.084 | 29 | 1 | 4.077 / 4.046 | 38,539,264 |
| 2 | 2.174 | 3.512 | 7.686 | 28.066 | 18 | 1 | 3.815 / 3.664 | 38,166,528 |
| 3 | 2.178 | 3.494 | 7.102 | 26.833 | 15 | 1 | 3.831 / 3.790 | 39,002,112 |

三輪的 21,600 個量測步中有 62 步超時，最大落後 11.417 ms。含暖機共 27,000 步，客戶端送出 432,000 筆輸入，完整接收 144,000 份快照，沒有合併或跳過。每輪上行 167,328 位元組、下行 523,020,128 位元組，量測段平均每模擬秒入列 3,487,019 位元組。三個助手每輪各有 9,000 次已確認的調整與復原，所有調整均無失敗或略過。453 次主機抽樣沒有發現建置程序，主機 CPU 中位數依序 62.8%、61.4%、62.5%。

與前版 `17b4d51a` 在同一程序連續執行並切三段不同，本輪每次重啟。NPC 及網路實作也有改動，因此不能把長測差異全部歸於排程選項。同一執行檔的交錯短測見下節。玩家與伺服器共用同一台 Windows 開發機，量測的是記憶體內推進。仍需在 S1 以獨立負載主機驗證，未證明一般持久化提交亦可達標。

原始紀錄在 `.runtime/m15/dispatch/long/`，當中的 `round-1.json` 至 `round-3.json` 逐步保留 `load.warmup.samples` 和 `load.rounds[0].samples`，每輪以第 1 步重新起算。每個 `obs-*` 目錄存放起訖時間、環境與每秒抽樣。保留原始檔時可執行以下命令，從來源重算網路建置身分，比對島嶼與負載兩套交握、解壓前後執行檔與每份報告，重算各輪分位數。若指定輸出已存在，僅核對內容。

```powershell
python -B scripts/m15_priority_report.py .runtime/m15/dispatch --release .runtime/m20/tide --output docs/game/M15_TIDE_TIMING.json
```

### 同一建置的兩種交握摘要

[專服的 make_world 和 lock_for](../../game/network/module.cpp) 把世界、設定、種子、動態剛體數、網路模組建置、NPC 與碼頭開關寫成鍵名排序的緊湊 JSON，對這七項計算 `simulation_digest`。兩種配置同樣採用 `seed=1`、`enable_npc=true`、`dock_enabled=false` 及 [network/module.cmake](../../game/network/module.cmake) 產生的 `build=ca988282b1ae4a95e6d8b8a9f36f95f0798a1b4734576cba1d3d54b1b5aab67b`。排程選項不參與模擬摘要。

| 實例設定 | world 和 profile | bodies | simulation_digest |
|---|---|---:|---|
| 預設島嶼 | `island` | 0 | `5724c883622a4ec3efaec63dff91c10330da76e6797f151dfb48590d3e8d1884` |
| [雙世界負載](../../scripts/bench_m15.py) | `benchmark` | 64 | `c7d1a8b9b38dc8a57e9438eddc3c4a8ac1eaef3f270a32a4ad462cf18dc612cb` |

第一列同時出現在 `.runtime/m20/tide/packages/index.json` 的 `compatibility.network` 和 `evidence/headless-cross.json` 的 `handshake`。後者記錄兩平台四種配對，首筆啟動參數為 `profile=island` 和 `seed=1`。第二列是三輪各自兩個世界的 `initial[].handshake` 實際回覆。兩列的網路版本、動作、結構、物理設定與步頻一致。上方[核對腳本](../../scripts/m15_priority_report.py)分別重算並比對兩套完整契約，不會以產品預設值取代負載設定。

## 問題定位

以 [17b4d51a 原封雙平台候選中的 Windows 長測](M15_RESULTS.md)為依據。逐步檔 `.runtime/m20/beacon/server-chronological.jsonl` 的 SHA-256 為 `4008d7c63893e797b18cb47397a49e7393bf11518eae859e640eeada1ad3f5a8`。排除暖機後有 21,600 步。步長取 1,000/60 ms，從排定時間到兩世界完成當期複製入列通知計算。

| 逾時類型 | 步數 |
|---|---:|
| 開始前已超時，工作本身在預算內 | 127 |
| 開始延遲在預算內，工作超時 | 120 |
| 兩者單算都超時 | 4 |
| 兩者相加才超時 | 157 |

其中 89 步在實際開始後，光是模擬完成就花了超過一個步長。對每步取最後完成的角色或剛體工作，51 步要等 8 ms 以上才開始，89 步的執行緒週期數都小於該工作在所有計時步的中位數兩倍。Windows 記錄的是執行緒週期數，無法從週期數推算被切換出去的確切時間。決定先測工作派發與喚醒。

## 候選設計

Windows 專服讀取子程序環境變數 `B3D_NET_TICK_BOOST`。只有值為 `1` 才啟用。啟用時只把原優先級為 NORMAL 的調度執行緒和三個模擬助手設為 ABOVE_NORMAL。調度者從等待固定時刻開始，助手從收到喚醒前開始，當步完成或發生例外時各自復原。其他優先級保留，系統設定、程序類別、CPU 親和性、監聽處理、資料傳輸與玩家端都不調整。功能預設關閉。

普通即時場景及負載場景共用專服調度執行緒。普通場景仍走原有持久提交，三個助手只用於負載場景。管理員用 `game.net.inspect` 查 `tick_priority`。陣列第零項是調度者，其後三項是助手。`raised` 和 `restored` 計入已由作業系統讀回確認的次數。`skipped` 表示原優先級不符合，`failed` 表示讀取或變更失敗。查詢時調度者可能正在等待下一個時刻，升級次數會多一次。助手在每步結束時已復原。

## 對照規則

同一份專服與原生客戶端執行檔，依停用、啟用、啟用、停用順序，每組各跑 900 步，含啟動。每組相同的兩個世界，各 64 個動態剛體、8 名角色與 NPC，合計 16 個本機 TCP 客戶端。程序驗證輸入、每三步快照、計時點、工作者週期及權威步數。這是同機短測，無法代表 [S1 分機三輪驗收](M15_ENDPOINT.md)。

| 次序 | 合併 p50 / p95 / p99 ms | 最大 ms | 超時步數 | 最慢助手開始 p99 ms | 主機 CPU 中位數 |
|---|---|---:|---:|---:|---:|
| A1 停用 | 2.466 / 9.248 / 23.045 | 46.874 | 20 | 8.575 | 67.05% |
| D1 啟用 | 2.162 / 3.245 / 4.641 | 11.984 | 0 | 0.086 | 68.00% |
| D2 啟用 | 2.128 / 3.439 / 8.395 | 24.304 | 4 | 0.098 | 55.75% |
| A2 停用 | 2.358 / 7.585 / 21.465 | 43.154 | 16 | 7.261 | 61.20% |

每組 14,400 筆輸入、4,800 份完整快照，下行 52,312,512 位元組，沒有合併或跳過。每秒主機抽樣均未發現建置。D1 和 D2 的三個助手各調整和復原 900 次，調度者查詢當下分別 931/930 和 930/929 次。無跳過、失敗或其他優先級。另用一般 `island` 兩世界設 `realtime=true`，管理查詢看到調度者 23/22 次，三個助手均為零，確認一般場景也使用這個排程入口。兩組短測均顯示助手開始得較早。主機使用率不同，不能直接預測異機長測的改善幅度。

短測及兩組普通場景報告在 `.runtime/m15/dispatch/`。短測的 `summary.json` 雜湊為 `eb90fe3dfb22bd7f3fc0b41157d5c50be2797ca20894b355f1809e40fadbfe69`，內有各報告名稱與摘要。使用封存於 `short/` 的 Windows 專服 `986264bb6719049af9b794939cf45369ca49a6c6cabf2a6176634a6a1828cc71` 和客戶端 `ed6c4a47ab3766a222ca812328b4dbd5a2c4b4ac2aabcd8c7b4a376139b805e4`。短測使用隔離的較早 NPC 來源，並未改動既有交付包。

## 重建與重驗

從專案根目錄執行。下面使用新資料夾，保留原始紀錄。開啟前可先以 `b3d-server.exe --capabilities` 確認有 `tick_priority`。只有新啟動的專服會讀取設定，既有專服不變。量測使用 [bench_m15.py](../../scripts/bench_m15.py) 和 [observe_game_bench.py](../../scripts/observe_game_bench.py)，觀測工具需要 psutil。

```powershell
& .\scripts\build_m6.ps1 -EnvironmentOnly
$work = ".runtime/m15/dispatch-$([guid]::NewGuid())"
New-Item -ItemType Directory "$work/long" -ErrorAction Stop | Out-Null
Copy-Item -LiteralPath game -Destination "$work/game" -Recurse
cmake -S "$work/game" -B "$work/build" -G Ninja -DB3D_SERVER_ONLY=ON -DB3D_RENDER=OFF -DCMAKE_BUILD_TYPE=Release "-DCMAKE_CXX_COMPILER:FILEPATH=$((Get-Command cl.exe).Source)"
if ($LASTEXITCODE) { throw "無法設定建置" }
cmake --build "$work/build" --parallel 2 --target b3d-server b3d-client
if ($LASTEXITCODE) { throw "無法建置" }
$prior = $env:B3D_NET_TICK_BOOST
try {
    $env:B3D_NET_TICK_BOOST = "1"
    foreach ($r in 1,2,3) {
        python -B scripts/observe_game_bench.py "$work/long/obs-$r" -- python -B scripts/bench_m15.py --exe "$work/build/b3d-server.exe" --client "$work/build/b3d-client.exe" --ticks 9000 --timeout 270 --output "$work/long/round-$r.json"
        if ($LASTEXITCODE) { throw "第 $r 輪未完成" }
    }
} finally {
    $env:B3D_NET_TICK_BOOST = $prior
}
python -B scripts/m15_priority_report.py $work --output "$work/timing.json"
```

如需重做交錯短測，依序使用 `0`、`1`、`1`、`0`，每次另選資料夾並傳 `--ticks 900`。這些短測的樣本全在 `load.warmup.samples`，不適用三輪長測的判定程式。
