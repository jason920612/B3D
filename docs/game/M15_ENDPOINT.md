# M15-A06 異機客戶端輸入量測

伺服器與用戶端都只連到各自的 `127.0.0.1`。跨主機使用操作者已授權的 SSH 本機埠轉送。腳本不會建立 SSH 連線、修改防火牆、上傳檔案或索取 SSH 憑證。只有一台機器時，省略 `--remote`，由同一個腳本啟動 16 個原生用戶端，保留同機對照結果。

## 伺服器端

使用同一版建置的 `b3d-server` 與 `b3d-client`。下例在專案根目錄執行，請把執行檔路徑換成實際建置位置。Windows 加上 `.exe`。

```sh
python scripts/bench_m15.py --exe ./build/b3d-server --remote --ticks 27000 --timeout 1200 --output host-report.json
```

看到 `ready: true` 後，記下輸出的 `endpoint`、`grants` 與 `ticks`。伺服器已建立兩個實例、各 8 名玩家，等待 16 條訂閱。每份授權自核發起 1,800 秒內可開啟訂閱。若需重新執行，使用新授權和新報告檔名。

1. 在用戶端主機沿用已授權的 SSH 連線，將該機的本機埠轉送至伺服器主機輸出的本機埠。例如轉送兩端分別是用戶端的 `127.0.0.1:45115` 和伺服器輸出的 `127.0.0.1:<port>`。兩端的埠號可不同。請使用已確認的 SSH 主機身分與私有連線。
2. 經授權的加密通道只傳遞 `grants` 目錄中的 16 份 `<connection_id>.json`，每份對應一名玩家的一條連線。目的端使用獨立私人目錄，Linux 檔案限用戶本人讀取，例如模式 `0600`。Windows 以 ACL 限制該用戶。不要傳遞上層的 `network/endpoint.json`、工作區、回復點或 SSH 私鑰。

## 用戶端

```sh
python scripts/m15_endpoint.py --client ./build/b3d-client --endpoint 127.0.0.1:45115 --grants ./private-grants --ticks 27000 --out client-report.json
```

兩端的 `--ticks` 必須一致。只檢查接線時，可用較短的 3 倍數，例如 120，以涵蓋第一批之後的補送。用戶端腳本會核對 16 份授權的任期、實例及玩家，再分別啟動 16 個程序，以 stdin 送出 `game.net.benchmark`。端點位址只能指定本機 IPv4 埠，無法僅憑地址取得資料。每個原生程序自行讀取授權、產生固定路線並驗證快照。結束後請依原本的管理流程移除用戶端私人目錄中的臨時授權，關閉這次量測的轉送。

## 權限與證據

- 每份授權的 `operation`、`authority_epoch`、`instance_id`、`caller`、`player_id` 與 `connection_id` 固定。另含 `version`、`expires_at` 與獨立隨機 `key`。權威端以本任期的記憶體紀錄為準，量測授權由 `game.net.join` 的 `benchmark_grant=true` 核發，僅允許該名玩家在量測串流內上傳指定路線，不能呼叫一般輸入 API、檢視其他玩家、切換實例或執行管理指令。`watch_grant=true` 仍僅授權 `game.net.watch` 唯讀訂閱，兩種授權互斥且不得混用。首次握手以連線 ID 選取授權，並驗證訊息與回覆。機密性由 SSH 提供。
- 每人以 `input_seq == target_tick` 從 1 開始，依玩家編號奇偶選擇水平移動 ±0.5，每 45 步反向。上行訊息為起始序號、冒號和逐步的 `+` 或 `-`。16 人各先送最多 60 步，之後依已驗證快照，剩下 30 步以內時續送最多 30 步。權威端驗證路線、序號與最多 60 步的提前量，逐步取用已收資料。缺步或中斷會造成量測失敗，不補值、不延後排程。唯讀組不產生量測輸入。
- `input_source=clients` 的主機報告保留 `load.inputs`，依實例與玩家逐一比對用戶端 `clients` 每列的 `inputs`。核對 `first_seq`、`last_seq`、`count`、`batches`、`up_bytes` 和每輪 `rounds` 的序號範圍、暖機及正式步數。每人的權威 `consumed` 應等於目標步數。同機由 `clients.inputs_accounted` 記錄核對結果，異機可匯入 `scripts.m15_endpoint.inputs_accounted(host["load"], client, host["target_ticks"])` 核對兩份 JSON。
- 報告只保留量測欄位，不記錄授權內容。用戶端 `passed` 表示全部用戶端已完整提交預期序列並收到目標 tick，且每人 `frames + skipped == ticks / 3`。請另核對兩份報告的任期與 tick，並將主機的暖機及正式輪次中 `combined.packets` 與 `combined.coalesced` 加總，比對用戶端的 `frames + skipped` 及 `skipped`。無合併時 `down_bytes` 應對應 `queued_bytes`。這些數字不含 SSH、TCP 和認證標頭。
- 正式 A06 仍須附上實際兩台主機的硬體與系統、建置摘要、傳輸安排及主機端三輪完整資料。每輪暖機 1,800 tick，再量測 7,200 tick，各輪合併 p99 須不超過 16.67 ms。單靠 `passed`、同機測試或連線轉送不能證明符合 S1。此說明不代表已在外部主機完成量測。

## 本機短測與舊報告

2026-12-29 Windows 同機原生建置實測 600 步。16 個原生客戶端各送 19 批、600 筆，兩端逐人核對共 9,600 筆，上行負載 10,752 bytes。伺服器消費全部序號，客戶端驗證 3,200 幀，合併 0 幀。`scripts.m15_timing_report.input_summary` 重新核對通過。暖機合併 p99 為 29.79 ms，逾時 27 步。這份短測未進入正式輪次，無法判定 S1。另以 123 步實測最後一批不足 30 步，並以合成資料確認任期不同、玩家重複、少消費一步及跨輪抵銷均無法通過。

舊版由權威端自行產生移動輸入，客戶端只接收快照。舊報告的下行檢查仍可參考，無法補認客戶端輸入。新版的客戶端持續上傳，權威端只接收通過固定路線檢查的資料。量測仍以每步原定時間到完成排入快照佇列計算，不包含逐步落盤或等待客戶端確認的來回時間。

可在專案根目錄設定 `B3D_TEST_SERVER` 指向獨立建置的 `b3d-server`，同目錄放置 `b3d-client`，再執行 `python -m unittest tests.test_m15_inputs`。未設定時僅檢查合成資料。
