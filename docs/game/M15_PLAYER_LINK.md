# M15 原生玩家授權與 M20 配對驗收

`b3d-server` 可核發限時、單一世界、單一玩家的邀請。玩家使用同版 `b3d-client`，各端可用 `--schema` 或 `--capabilities` 查 `player_link`。兩支程式沿用既有 Windows CNG 或 Linux OpenSSL libcrypto，不需要 Blender、Python 或編譯器。舊版沒有此欄位，不能混用兩版的二進位檔或檢查點。請用新的私有資料根。

## 從 CLI 查詢產品能力

使用包含兩支原生執行檔的[獨立專服組態](M20_HEADLESS.md)，先在各端執行以下查詢。命令從 PATH 示意，若從目前目錄啟動，Windows 用 `.\b3d-server.exe`，Linux 用 `./b3d-server`，客戶端依此類推。

```text
b3d-server --schema
b3d-client --schema
```

| 查詢位置 | 從 JSON 判斷可用操作與權限 |
|---|---|
| 管理端 `b3d-server` | 在 `operations` 找 `game.net.invite`、`game.net.invite_status`、`game.net.revoke` 及各自的 `required`、`optional`。只有可讀本機權威私有根目錄且以 owner 操作的管理者能呼叫。 |
| 玩家端 `b3d-client` | 先取 `player_link.operations` 限定可用的四個操作，再合併 `player_link.required` 與各操作在 `operations` 下的必填欄位。檢視只接受本人連線，不能用本機通用選填欄位要求管理資料。客戶端沒有邀請或撤銷命令。 |
| 兩端 | 核對 `player_link.default` 是 false、`max_instances_per_grant` 為 1 和 `remote_requires` 列出的外部通道前提。查詢本身不會開埠，也不會核發授權。模擬握手摘要在實際加入時比對。 |

工作空間 CLI `b3d` 保留既有的 M15 本機命令表，不代理本頁的邀請管理或玩家授權檔。即使某項產品有同名 `game.net.join`，也不代表它能核發或接受這類邀請。請按實際執行檔的 `--schema` 探索。若缺少上述欄位或操作，改用支援此功能的原生專服及配對客戶端。

## 連線邊界

* 預設沒有玩家入口。管理者核發第一份有效邀請時，權威另外建立一個動態 `127.0.0.1` 玩家埠。所有操作都只允許 IPv4 回環。玩家入口無法使用管理選擇器，僅處理單人加入、檢視與基準確認、本人輸入、離開。管理與玩家各有獨立的 32 個併發請求名額。
* 僅將 `player_endpoint` 指向玩家。**不得轉送原有管理埠**，不得將 `network/endpoint.json`、資料根、檢查點、其他玩家的授權或任何管理員憑證給玩家。兩端應用不同的系統帳號與私有目錄，避免玩家直接存取權威資料。
* 同機演練可直接使用回傳的玩家埠。跨機僅供已經過管理者授權、驗證兩端身分並加密的外部通道，例如受限的 SSH 轉送。玩家將 `endpoint` 設為通道在自己機器的回環端點。程式不建立、驗證或管理這條外部通道。沿用 M15 已有的 HMAC 驗證訊息，它不提供內容加密。此功能未開放直接外網連入，也未實測 SSH 或異機網路。
* 每次加入只對應一個玩家角色，無法申請觀眾、管理、轉移、壓測或一般串流權限。既有 watch 與 benchmark 授權各有原本用途，不能當作本操作的邀請。玩家僅接收近距離公開視圖及自身的私有欄位、輸入裁決，不會收到管理埠、程序 ID、管理金鑰或完整世界檢查點。

## 管理端

用 `b3d-server --root <私有管理目錄> --request` 每次從 stdin 接收一行 JSON。Windows 可加 `.exe`。先啟動目標世界，然後邀請一位玩家。下列範例每行分別呼叫一次。

```jsonl
{"protocol":"1.0","request_id":"start","operation":"game.net.start","targets":["dock"],"parameters":{"profile":"island","seed":71}}
{"protocol":"1.0","request_id":"invite","operation":"game.net.invite","targets":["dock"],"parameters":{"player_id":"alice","ttl_seconds":300}}
```

取得第二次回覆的 `result.items[0]`。其中 `grant_id` 是邀請識別碼，`player_endpoint` 是獨立玩家入口。外層 `result.endpoint` 只限管理端使用。期限預設 300 秒，可選 1 至 1800 秒。每個權威可同時記錄 128 份邀請，已離開但尚未撤銷的統計也會占用名額。世界本身的玩家容量與輸入序列上限仍然適用。

透過已驗證的私密管道只交付該玩家的 `<私有管理目錄>/network/players/<grant_id>.json`，放到另一個私有目錄的 `<grant_id>.json`。Linux 限本人讀寫，例如目錄 0700、檔案 0600。Windows 限制 ACL 僅允許預期帳號。邀請檔含密鑰，勿把完整內容放入命令列、日誌、版本控制、收據或發行包。

## 玩家端

以 `b3d-client --root <私有玩家目錄> --request` 逐次呼叫。將下列示意值替換為邀請內的 `instance_id`、`grant_id`、`authority_epoch`、`caller`、`player_id` 和已核准的玩家端點。不得省略 `grant_id`。客戶端自動載入檔案及握手欄位，無需在請求內放密鑰。輸入與檢視另外使用加入成功回傳的 `connection_id`。

```jsonl
{"protocol":"1.0","request_id":"join","operation":"game.net.join","targets":["dock"],"parameters":{"role":"player","grant_id":"GRANT","caller":"player:alice","player_id":"alice","authority_epoch":"EPOCH","endpoint":"127.0.0.1:PORT"}}
{"protocol":"1.0","request_id":"input","operation":"game.input.submit","targets":["dock"],"parameters":{"grant_id":"GRANT","caller":"player:alice","player_id":"alice","authority_epoch":"EPOCH","endpoint":"127.0.0.1:PORT","connection_id":"CONNECTION","input_seq":1,"target_tick":1,"actions":[{"action":"interact","value":true}]}}
{"protocol":"1.0","request_id":"check","operation":"game.net.inspect","targets":["dock"],"parameters":{"grant_id":"GRANT","caller":"player:alice","player_id":"alice","authority_epoch":"EPOCH","endpoint":"127.0.0.1:PORT","connection_id":"CONNECTION"}}
```

* 單份邀請只能成功加入一次。六個握手欄位、權威任期、世界和身分均要符合。錯版不消耗成功名額。預設客戶端核對初始封包並自動確認基準。若明確使用 `auto_ack:false`，須先驗證封包並以 `game.net.inspect` 帶入 `ack_baseline`。只有 `ready:true` 後才能輸入。
* 範例假設世界起始 tick 0 且玩家未曾加入。沿用帳號時請檢查 `closed_seq` 和目前 tick。相同序號及相同輸入可重查結果，變更內容會衝突。預設非即時世界由管理端執行 `game.net.step`，參數 `{"ticks":1}`，再由玩家查詢 `verdicts` 確認是否套用。送達後的 `queued` 尚不等同 `applied`。
* 離開時沿用最後一筆的目標與參數，改操作為 `game.net.leave` 並使用新 request_id。伺服器刪除原邀請檔並放棄記憶體中的密鑰，僅留統計到撤銷或期限截止。玩家自行移除私有副本。若加入成功後失去回覆，由管理者撤銷後重新核發，避免重複連入。

## 狀態與回收

管理者只在本機按單一目標及 `grant_id` 查詢、撤銷或停止世界。

```jsonl
{"protocol":"1.0","request_id":"status","operation":"game.net.invite_status","targets":["dock"],"parameters":{"grant_id":"GRANT"}}
{"protocol":"1.0","request_id":"revoke","operation":"game.net.revoke","targets":["dock"],"parameters":{"grant_id":"GRANT"}}
{"protocol":"1.0","request_id":"stop","operation":"game.net.stop","targets":["dock"],"parameters":{}}
```

`invite_status` 回傳 `rejected_handshakes`（進入權威檢查的握手不符次數）、`accepted_joins`、`connection_id`、`last_input_seq`（已排入或生效的最大序號）、`left`。撤銷立即解除該連線並回傳 `revoked:true`，其後不能再查。期限到達或世界正常停止也會回收。權威重啟後不再信任舊邀請。若程序異常中止，應由管理者清理留在私有目錄的失效檔案。

## 本機驗收

以同版原生 server/client 所在目錄執行 `python -B scripts/check_m15_player_link.py <目錄>`。此處 Python 僅用於開發驗收。腳本使用兩個世界與臨時帳號，分別驗證管理權、錯版、重複加入、確認基準、跨玩家輸入拒絕、同序號重送、目標世界隔離及四種正常清理。另以 `python -B scripts/check_m15.py --server <專服檔案>` 核對原有本機流程。

[Windows 回環紀錄](M15_PLAYER_LINK_WINDOWS.json) 和 [Linux 回環紀錄](M15_PLAYER_LINK_LINUX.json) 使用專服組態編譯。兩者皆以 `independent_hosts:false`、`external_tunnel:false` 記錄，不能當作異機收據。
