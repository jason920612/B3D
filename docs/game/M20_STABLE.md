# M20 本機穩定通道

`stable` 在指定工作空間的發行歷史中記錄一筆本機選擇。它不會產生簽章、上傳產品、切換更新倉庫、修改存檔或更動已開啟的連線。預設沒有管理端設定，`stable` 拒絕執行。現有[預覽](M20_LOCAL.md)不含正式身分、獨立實機核准或散布許可。

## 管理端

主機管理者須保護控制端程式、Python 相依、發行記錄、可信檔案及主機時間，避免一般請求者直接寫入。控制端在受管理的主機帳號下執行。本地資料庫不能防止具有直接檔案寫入權限的人改寫或回復整個工作空間。權利人應先決定允許的服務帳號、簽署人、權利範圍和實機審查政策。這些設定沒有隨產品交付。

管理端在 Windows 從 64 位元 `HKLM\SOFTWARE\B3D\M20` 的 `StableController` 讀取 `REG_SZ` JSON。Linux 從 `/etc/b3d/m20-stable.json` 讀取 UTF-8 JSON，檔案與祖先目錄應由 root 所有，群組和其他人不可寫入，禁止連結。沒有請求參數、工作空間檔案或環境變數可選擇信任根。控制端不會自行建立這些設定。

最外層物件只含 `schema` 和 `bindings`。`schema` 固定為 `b3d.stable.controller.1`。`bindings` 是陣列，恰好一筆符合以下前五個欄位才允許申請。回退候選也要有有效設定。

| 欄位 | 來源和用途 |
|---|---|
| `workspace_root` | 主機解析後的工作空間完整絕對路徑 |
| `workspace_id` | 工作空間資料庫識別碼 |
| `branch` | 邏輯分支名稱 |
| `release_id` | 完整候選識別碼，綁定索引及世界集合 |
| `operator` | Windows 的 SAM 相容帳號名稱或 Linux 有效 UID 對應的使用者名稱 |
| `trust_path`、`trust_sha256` | 工作空間外的[信任設定](M20_APPROVAL.md)絕對路徑與預先固定的摘要 |
| `approval_root` | 工作空間外由管理者保護的本機絕對目錄，按交易識別碼分目錄存放三份文件及其簽章 |
| `qualification` | [實機資格完整輸入物件](M20_QUALIFICATION.md)，須含 `store`、`policy`、`policy_sha256`。政策與實測清單摘要都要符合信任設定 |

## 操作次序

1. 用 `game.release.inspect` 讀取相同世界集合下的 `channels`，只看 `stable` 的最新代次。首次使用第 0 代和空前版。後續使用最新代次與完整前版識別碼。
2. 向 `game.release.verify` 提交下列 `parameters`。替換候選識別碼。不能同時給 `evidence_dir` 或 `evidence_manifest_sha256`。每次新申請均使用新冪等鍵。

```json
{
  "release_id": "<候選識別碼>",
  "stable_intent": {
    "operation": "promote",
    "expected_generation": 0,
    "expected_release_id": null,
    "reason": "首次本機選用"
  }
}
```

3. 控制端重開八包，重算八格實機資格。通過才會傳回 `report.stable_subject`，此時 `report.stable` 仍為 `false`。三個外部角色依[簽核契約](M20_APPROVAL.md)核對完整主體。管理者將六份檔案放入 `approval_root/<transaction_id>/`。
4. 使用相同工作空間、分支及世界集合，向 `game.release.promote` 提交下列 `parameters`。回退改用 `game.release.rollback` 且上一步意向的 `operation` 也須為 `rollback`。回退目標須已出現在同通道更早的歷史中。原因省略時採用操作名稱。

```json
{
  "release_id": "<候選識別碼>",
  "channel": "stable",
  "expected_generation": 0,
  "expected_release_id": null,
  "reason": "首次本機選用"
}
```

5. 控制端在 SQLite 寫入交易中比較前版與代次、檢查最新報告、重驗原包、實機資格和三方簽核。同代競爭只能成功一次，其他新請求回傳 `REVISION_CONFLICT`。成功時同時寫入報告及事件。`event.report_digest` 對應該次報告，`event.transaction_id` 對應簽核主體。後續可用 `game.release.inspect` 讀取。

重新驗證失敗時，失敗報告會使舊申請失效，通道代次維持原值。即使原始檔已恢復，也需重新驗證。一般預覽校驗同樣會取代先前的申請。重送相同冪等鍵只會讀取舊工作的結果，不能恢復資格或重複切換。

## 隔離測試

`python -B -m unittest tests.test_m20_stable` 使用暫存工作空間、合成封裝、模擬主機設定及模擬資格結果。若已安裝 `cryptography`，測試亦使用一次性金鑰驗證交易簽核。此測試不代表八格實機已通過或真實發行已獲准。
