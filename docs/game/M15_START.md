# M15　本機獨立伺服器

本機首版使用 TCP 回環位址，一個工作區分支可管理多個實例。伺服器與其他客戶端分程序執行，客戶端離開後仍保有權威狀態。以同一作業系統帳號下的可信任工作區為授權範圍。請勿將端點、工作區目錄或其讀寫權限開放給其他人。外網服務、跨主機移交及 QUIC 尚未開放。

## 建置及呼叫

在 Windows 原始碼根目錄執行以下命令。只建置 `network` 可檢查連線、移動、搶鑰匙及移交。啟用 `physics` 才能執行平台碰撞和 A04。加入 `assets,physics,play` 才會以完整島嶼玩法推進角色。部署請使用無畫面建置。

```powershell
.\scripts\build_game.ps1 -Headless -Modules assets,physics,play,network -Target b3d-game
$server = '.\.runtime\game\build\b3d-server.exe'
& $server --capabilities
& $server --schema
python scripts/check_m15.py --server $server --scenarios A03 A04 --out .runtime/m15/report.json
```

Linux 建置使用 `game/linux` 的 CMake 專案，執行檔名為 `b3d-server`。程序從 stdin 接受一行協議 1.0 JSON，stdout 輸出一行回覆。下列 PowerShell 示範無須 Blender 或 Python，使用新目錄避免覆寫。使用相同目錄的另一個終端能繼續操作。

```powershell
$root = Join-Path $env:TEMP ('b3d-net-' + [guid]::NewGuid())
function Invoke-GameNetwork($op, $params, $instances = @('island'), $options = @{}) {
    $request = @{
        protocol = '1.0'
        request_id = [guid]::NewGuid().ToString()
        operation = $op
        targets = @($instances)
        parameters = $params
        options = $options
    }
    $reply = $request | ConvertTo-Json -Depth 16 -Compress | & $server --root $root --request | ConvertFrom-Json
    if (!$reply.success) { throw ($reply.error | ConvertTo-Json -Depth 8) }
    $reply.result.items
}
Invoke-GameNetwork game.net.start @{profile='island'} @('island','control')
Invoke-GameNetwork game.net.start @{profile='coast'} @('coast')
$players = @{}
foreach ($name in 'alice','bob') {
    $players[$name] = Invoke-GameNetwork game.net.join @{role='player';player_id=$name;caller=$name}
}
foreach ($name in 'bob','alice') {
    Invoke-GameNetwork game.input.submit @{
        connection_id = $players[$name].connection_id
        authority_epoch = $players[$name].authority_epoch
        caller = $name
        player_id = $name
        input_seq = 1
        target_tick = 1
        actions = @(@{action='interact';value=$true})
    }
}
Invoke-GameNetwork game.net.step @{ticks=1}
$island = Invoke-GameNetwork game.net.inspect @{}
$island.events
Invoke-GameNetwork game.net.transfer @{
    player_id=$island.state.key_owner
    destination_instance_id='coast'
} @('island') @{idempotency_key='move-1'}
Invoke-GameNetwork game.net.inspect @{} @('island','control','coast')
Invoke-GameNetwork game.net.stop @{drain_ticks=120} @('island','control','coast')
```

玩家包的 `b3d-client --root <dir> --request` 開放 `game.net.join`、`game.net.leave`、`game.net.inspect`、`game.input.submit`，新版另有唯讀訂閱 `game.net.watch` 和送入限定路線的 `game.net.benchmark`。需傳非 `owner` 的 `caller`，加入後使用自己的 `connection_id`。以 `b3d-client --schema` 查詢可用欄位。正式使用仍限同機的受信任工作區，跨系統實驗另見[驗收紀錄](M15_RESULTS.md)。

原始碼版 `b3d game net` 也登錄相同操作，使用 `b3d help game net join` 查閱該版本的 CLI 與 JSON 範例。指定已初始化的工作區和相同分支。CLI 的根目錄由工作區與分支決定，和上述自行指定的暫存目錄分開。可在 `start`、`stop`、`test`、`replay` 加入 `--async` 取得持久任務。移交另需指定 `--idempotency-key`。

## 連線、裁決與恢復

- 預設管理者別名為 `owner`，其他 `caller` 只能以各自連線操作。別名在同一受信任帳號內區分操作者。每次往返使用本機端點檔案內的憑證驗證訊息。報告只保留連線 ID 與任期。只接受 `127.0.0.1`，埠 0 表示由作業系統挑選。
- `start` 以明確 `instance_id` 建立實例或恢復既有回復點。預設手動步進，`realtime=true` 才按 60 Hz 自動推進。每實例預設 8 位玩家，至多 64 位。每個分支持久索引最多保存 32 個實例。實例名稱固定其內容版本。不同內容請另取實例名稱。
- `join` 自動比對協議、schema、動作表、建置與模擬設定，回傳 `packet`。預設在本機驗證完整基準後自動確認。若設定 `auto_ack=false`，請先驗證並套用整份基準，再用 `inspect` 帶 `connection_id` 和 `ack_baseline`。確認前不能送出動作。觀眾不會收到私人背包。完整基準可能分塊，需按陣列次序串接 `chunks`。差異的 `base_id` 必須存在，否則用 `resync=true` 重新取得完整基準。
- `input_seq` 自 1 起算，保留 64 個已結案序號和 64 個未結案序號的視窗。每玩家每 tick 一組動作，接受接下來 120 tick。用 `inspect` 查 `closed_seq`、`verdicts` 及 `events`。輸入被採用後仍須查看遊戲裁決。用 `after_tick` 續讀最近 256 筆事件。缺少動作時採中性值，離線 300 tick 後移出活動角色集合並保留進度。
- 在含 `world` 的專服中，移交至 `profile=coast` 時會使用目的世界 ID 和種子生成 M12 的 `1,0` 公路分區。準備階段預留道路段、容量及鑰匙，撤銷舊串流並結清排隊輸入。提交時重新核對落點，若位置受阻可用同一鍵中止。目的端可先重新加入取得基準，從 `active_from_tick` 起啟動角色。僅編譯 `network` 的版本只提供一般實例移交，沒有 M12 道路落點。詳見[跨世界移交驗收](M15_TRANSFER.md)。
- `transfer` 需要 `options.idempotency_key`。可先傳 `phase=prepare` 凍結玩家，再用同一鍵送 `commit` 或 `abort`。目的實例也須在同一索引下。中斷後重新啟動兩端，從 `inspect` 的 `transfer_id` 查詢狀態。提交後在新實例重新加入。失去連線的舊實例不能繼續提交該玩家輸入。
- 非壓測世界在回覆前原子替換 `network/checkpoint.json` 並核對回復摘要。最後一個實例停止後程序結束。排空預算不足時回傳 `WAIT_TIMEOUT`，保持停止收件，再次呼叫 `stop` 排空。一般步進的回復點省略連線的快照快取。管理程序重啟時捨棄所有舊連線，重新加入須套用新基準。中斷後重啟產生新任期，保留已結案交易，未採用的舊輸入以 `authority_lost` 結案。

## 驗收範圍

`scripts/check_m15.py` 以新的獨立目錄啟動本機多程序，驗證 A01、A02、A05，後者在移交準備及提交後各強制中止一次程序。加上 `--scenarios A03 A04` 會執行可重播的投遞與歷史物理測試，輸出紀錄至報告旁。A03 的延遲與遺失發生在應用層投遞佇列，A04 的隔離測試另有[正常連線的實測版本](M15_LIVE.md)，由兩個獨立世界接收相同輸入，分別開啟與停用客戶端預測。

`scripts/bench_m15.py` 使用兩個 `benchmark` 實例，每個世界各有 8 名角色及 64 個動態剛體。預設從同目錄啟動 16 個原生 `b3d-client` 程序，使用各自的 `benchmark_grant` 進行 TCP 長連線。客戶端先送最多 60 步的限定動作，之後按已確認的快照分批續送最多 30 步。全部就緒才開始推進，缺步即失敗。每三步各傳一份完整快照並在接收端驗證。若改用 `watch_grant`，只可接收快照，無法以此證明客戶端輸入。兩種授權互斥，單輪不得混用。

原始碼版以排程執行緒及三個常駐工作執行緒分別推進兩個世界的角色和剛體。各世界的兩項工作都完成後，最後完成的執行緒直接編碼該世界的八份快照，先篩選可見內容，僅共用公開片段。兩世界的 16 份快照都入列後才通知傳輸端。逐步報告的 `combined_ms` 自預定時刻計至模擬和當步的入列通知全部完成，保留先前累積的延遲。網路送達和客戶端驗證另以實收數、合併數及位元組核對。`simulation_ms` 計到兩世界模擬都完成，`replication_ms` 從第一個世界模擬完成計至最後通知，兩個時段可以重疊。`encoding_ms` 取兩個世界各自編碼耗時中的較大值，與複製時間一樣只在每三步取樣。

原始碼版完成壓測後，可在各輪的 `samples.workers` 查看下列資料。時間偏移均以該步開始工作為零點，單位為奈秒。`scripts/m15_timing_report.py` 保留既有摘要格式，遇到這些資料時另核對工作順序、統計分位數，並在 `--samples` 輸出的逐步檔案中保留計數。

- `lanes` 依序為世界 A、B 的角色及世界 A、B 的剛體。各陣列每步記錄 `[開始偏移, 結束偏移, 執行緒計數差]`。第一項工作由排程執行緒直接負責。開始偏移含派工時間，最後一名助手的開始偏移不等同於作業系統純喚醒延遲。
- `encoders` 分別記錄兩個世界編碼的相同三欄，每三步一筆。`counter_unit` 在 Windows 為 `thread_cycles`，在 Linux 為 `thread_cpu_ns`。不可將 Windows 週期直接當成奈秒或依名目頻率換算。
- `joined_ns` 記錄每步全部工作返回排程執行緒的時刻。`delivery_ns` 每三步記錄 `[全部工作返回, 16 份入列完成, 全部通知完成]`。入列階段包含統計與帳務更新。工作返回與最後一項完成間的時間也包含工作執行緒清理及排程等待。

量測時只在記憶體推進，與一般世界的持久提交成本不同。同主機回環結果不足以證明符合 M15-A06 的 S1 雙機要求。[異機量測](M15_ENDPOINT.md)說明如何指定已授權的轉送端點。原始碼版一般玩家和觀眾可用 `game.net.stream` 訂閱連續可見狀態及事件。這條 TCP 連線與壓測授權分開。資料報延遲與丟失仍由接收端模擬。
