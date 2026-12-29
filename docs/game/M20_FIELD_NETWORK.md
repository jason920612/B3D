# M20-A02 雙端原生配對

這項補驗適用於含有受限玩家邀請的新版 `b3d-server` 與 `b3d-client`。凡是 `--schema` 沒有 `player_link` 的舊包都不符合。現有同機或 Windows／WSL 成果只驗證了原生回環流程，尚未證明四路異機連線。

| 無 GPU、顯示與音效服務的專服 | 玩家 |
|---|---|
| windows-x64 | windows-x64 |
| windows-x64 | linux-x64 |
| linux-x64 | windows-x64 |
| linux-x64 | linux-x64 |

## 事前條件

- 先依 [實機登記流程](M20_INDEPENDENT.md)完成四張原始實機收據。兩台專服、兩台玩家及各簽署者須由管理人員獨立審查。四張收據使用彼此不同的機器別名、機器資料摘要和執行者公鑰，排除建置機、WSL 與共用主機。硬體資料摘要只能發現重用或變動。實體機器和操作人員的獨立性須由見證人現場確認。
- 雙端都要有可信任的原包索引、該端原封產品包、Python 3.11 以上及離線採集套件。管理端在受信任的專案根目錄執行 `python -B scripts/m20_host_tools.py pack field-plus.zip --all-products --supplemental`。採集端在解壓後同時含有 `README.md` 和 `scripts/` 的根目錄執行下列採集命令。管理端的發派、審查與匯入命令仍在專案根目錄執行，驗證簽章另需 `cryptography`。
- 僅限獲授權的兩台測試機。管理者應事先確認可使用的受保護連線、兩端身分及時間同步。原生程式只提供 IPv4 回環端點。異機測試須使用管理方核准並驗證對端的加密傳輸，連至該次邀請所列的玩家專用埠。工具不建立對外監聽、不配置隧道、不改防火牆。禁止提供管理端點、`endpoint.json`、整個資料目錄或其他玩家授權。無安全傳輸時保留 `independent_network_unverified`。

## 每一路的操作

以下範例為 Linux 專服搭配 Windows 玩家。各值均須由管理者替換。索引和策略的 SHA-256 須來自已固定的可信資料，不能以測試端傳回的值取代。控制端先從最新四張實機收據、原包、策略和登記庫產生一次性挑戰。每一路各發一次。重新發出同組挑戰會立即使原通過紀錄無法沿用。

```text
python -B scripts/m20_field_network.py issue --store <登記庫> --policy <政策> --policy-sha256 <政策摘要> --index <index.json> --index-sha256 <索引摘要> --server linux-x64 --player windows-x64
```

將標準輸出的 JSON 以 UTF-8 無 BOM 另存為新檔 `pair.json`，由管理者計算檔案 SHA-256，分別以受信管道交付兩端。挑戰預設 48 小時內有效。伺服器和玩家的執行時段須重疊，完成及見證時間都須在挑戰有效期間內。

1. 專服端執行下列命令。程式在私有暫存目錄中從原包核對並執行專服，開啟 `island` 與 `control`。標準錯誤會列出一次性邀請檔位置及玩家專用埠。管理者只可將該單一邀請檔經受保護管道交給指定玩家，不能放進回執。原生邀請有效期 300 秒，請預先準備兩端，並於 290 秒內完成加入與輸入。

```text
python -B scripts/m20_pair_capture.py server --index <index.json> --index-sha256 <索引摘要> --challenge pair.json --challenge-sha256 <挑戰檔摘要> --output server.json
```

2. 玩家端使用此邀請的受保護傳輸在玩家本機提供的回環端點。邀請檔只應保存在本人的私有目錄，測試後移除。採集器只使用玩家包內的原生客戶端，不接受自行指定的執行檔。

```text
python -B scripts/m20_pair_capture.py player --index <index.json> --index-sha256 <索引摘要> --challenge pair.json --challenge-sha256 <挑戰檔摘要> --grant <受限邀請檔> --endpoint 127.0.0.1:<本機玩家埠> --output player.json
```

3. 兩側操作人員各用已登記的簽署服務對各自 JSON 的原始位元組作 Ed25519 簽章。將 `server.json`、`server.sig`、`player.json`、`player.sig` 放進同一個新的回執目錄。簽章均為 64 位元組二進位檔。任何一方失敗都不可自行補造材料。
4. 控制端把第一步的 `issue` 改為 `review-template`，保留相同參數，另加 `--bundle <回執目錄>`。控制端重算兩側的請求、回應及交叉關聯。範本預設為 `pending`，須由獨立見證人逐項確認，將 `confirmations` 逐項設為 `true`，填寫 UTC `reviewed_at` 和 `decision=approve`，其餘值不得更改。見證人對完成的 `review.json` 原始位元組簽署 `review.sig`。
5. 以相同參數把 `review-template` 改為 `admit`。控制端核對這六個檔案後，將資料存入登記庫。四路均完成後重跑[實機資格核對](M20_QUALIFICATION.md)。每次都必須重新核對當前四張收據、原包、雙端簽章、見證簽章及原始日誌。新收據、錯版、缺件、重用相同工作階段或任一路失效，都不能解除阻擋。

## 實際核對的行為

錯版玩家先送出不同的 `simulation_digest`，收到 `REVISION_CONFLICT` 和交握差異。專服確認同一受限邀請先拒絕一次，再接受一次正確交握。三筆輸入從排隊到套用均須可追溯。專服先讓控制世界前進 4 tick，島嶼仍在 0。再將島嶼推進 3 tick，控制世界狀態保持不變。玩家回執的事件識別碼必須與專服實際任務接受事件吻合。最後玩家離線、專服收回邀請並關閉兩世界。端點與邀請內容不會進入公開資格摘要。

開發用 `tests.test_m20_field_network` 只有在 `B3D_M20_PLAYER_LINK_BUILD` 指向已核對的測試建置時才執行原生回環。其餘測試使用暫存金鑰與合成紀錄驗證簽核及撤銷。兩者均不會產生獨立實機資格。
