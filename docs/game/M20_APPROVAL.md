# M20 外部簽核材料與離線驗證

穩定通道的每次升版或回退都需要三項獨立決定。權利審查方確認整組內容在指定範圍的使用條件，封裝審查方確認原封產品與索引，交易授權方確認只在指定代次切換。任一方未核准就無法完成核驗。現有預覽包不附正式信任設定、私鑰或真實簽核。

[驗證模組](../../b3d/m20_approval.py) 只讀取本機材料，使用與[實機驗收](M20_INDEPENDENT.md)相同的 `cryptography` Ed25519 公鑰驗證器。它不連網、不產生簽章、不更新通道。實際權利判斷、簽署人身分及審查紀錄由外部授權服務管理。驗證通過只表示三個受信角色都對這次交易作出相符的決定，仍須執行服務端的完整驗收、條件比較和交易提交。對外散布、上傳產品及更新倉庫簽署均不在這份決定內。

## 管理端的信任設定

管理者在請求之外固定一個本機一般檔案和該檔案原始位元組的 SHA-256。控制服務提供 `trust_path` 和 `trust_sha256`，並鎖定簽核材料位置。不得從專案、套件、簽核包、請求參數或其自帶公鑰取得信任。未設定、摘要不合、設定過期、缺驗證相依時一律拒絕。呼叫者可控制的目錄不能用來存放管理端設定。

所有 JSON 文件採用專案 `m20.encode`。鍵排序，UTF-8 無 BOM，保留非 ASCII 字元，不加空白或尾端換行，拒絕重複鍵或額外欄位。摘要和公鑰為 64 個小寫十六進位字元。時間為秒精度的 UTC `YYYY-MM-DDTHH:MM:SSZ`，有效期含起點、不含終點，依服務主機的 UTC 時鐘判斷。

| 信任設定欄位 | 內容 |
|---|---|
| `schema` | `b3d.stable.trust.1` |
| `public_keys` | 只含 `rights`、`package`、`transaction` 三個角色。每個值為預先登記的 32 位元組 Ed25519 公鑰，三者須互異，拒絕全零值 |
| `valid_from`、`expires_at` | 這一版設定的有效期間 |
| `policy_sha256`、`manifest_sha256` | 管理者核准的獨立實機政策與證據清單摘要。服務以 `trust_pins` 讀取，再由實機驗收端重驗資料 |

設定檔上限 16 KiB。更換角色或撤回設定時，管理者須停用舊設定與舊固定摘要。新設定的摘要不同，先前交易材料不能沿用。離線驗證不查詢遠端撤銷清單。

## 三方共同核對的交易

服務端先重驗完整索引及所有產品，重算實機資格，再呼叫 `make_subject`。所有欄位必填，沒有客戶端可替換的局部簽章。交易主體是完整 JSON 物件。

| 欄位 | 驗證意義 |
|---|---|
| `schema` | `b3d.stable.subject.1` |
| `release_id` | 移除索引自身 `release_id` 後，以 `m20.digest` 計算的識別碼 |
| `index_sha256` | 完整 `index.json` 原始位元組的摘要，涵蓋兩平台四產品的每一包、世界與相容表 |
| `scope` | `workspace_id`、`branch` 為非空字串，`targets` 為排序且不重複的非空世界 ID 陣列，`channel` 固定 `stable` |
| `conditions` | 下表的全部欄位 |
| `transaction_id` | 對去除本欄的主體執行 `m20.digest`，包含 schema、內容、範圍與條件 |

| conditions 欄位 | 要求 |
|---|---|
| `operation`、`reason` | `promote` 或 `rollback`，附非空原因。未提供原因時由服務填入操作名稱，再交付審查 |
| `expected_generation`、`expected_release_id` | 非負整數且可在 SQLite 遞增，布林值無效。初次切換只能升版，代次 0 配 null。後續代次須附現行版本摘要 |
| `qualification_sha256` | 完整 `b3d.qualification.1` 重驗結果的 `m20.digest`，包含實機收據與驗收結論。控制服務須另查資格成立且無阻擋項 |
| `policy_sha256`、`manifest_sha256`、`trust_sha256` | 前兩者須與管理端設定相同，第三者須與管理端固定的設定檔摘要相同 |

## 交接目錄與簽章

每次交易交接一個獨立目錄，只收下表六個一般檔案。每個 JSON 上限 1 MiB。對應的 `.sig` 是外部服務對該 JSON 原始位元組作出的 64 位元組 Ed25519 分離式簽章。缺件、夾帶設定、連結檔、交換角色、改動內容或過期都會被拒絕。

| 文件與簽章 | role | 唯一可接受的 decision | prior 的完整鍵集合 |
|---|---|---|---|
| `rights.json`、`rights.sig` | `rights` | `rights_cleared` | 空物件 |
| `package.json`、`package.sig` | `package` | `package_verified` | `rights_sha256` |
| `transaction.json`、`transaction.sig` | `transaction` | `transaction_authorized` | `rights_sha256`、`package_sha256` |

每份 JSON 恰含七個欄位。除表內的 `role`、`decision` 和 `prior` 之外，還包括固定的 `schema=b3d.stable.approval.1`、完整 `subject`、`issued_at` 和 `expires_at`。每個 prior 值都是對應前序 JSON 的 SHA-256。三份簽發時間不得倒序，效期都須落在信任設定期間內。交易有效至四者最早到期者為止。缺少部分權利、單一產品已核准或只有實機合格都不能代替整組決定。

`verify_approvals` 只回傳 `b3d.approvals.1` 收據，包含 `transaction_id`、`trust_sha256`、三份 JSON 摘要 `rights_sha256`、`package_sha256`、`transaction_sha256` 及 `expires_at`。錯誤回 `PERMISSION_DENIED` 和 `details.reason`。純驗證可重複執行，服務端仍須在提交時重核資格、時效和通道代次，防止同一授權重複切換。

## 合成契約測試

從專案根目錄執行 `python -B -m unittest tests.test_m20_approval`。測試只在暫存目錄建立合成信任清單與回覆，測試私鑰僅存於記憶體。涵蓋完整簽核鏈、無設定、角色分離、重新簽署但條件不符、換包或換目標、過期與缺件。沒有安裝 `cryptography` 時合成測試會標示跳過，不能當作驗收通過。
