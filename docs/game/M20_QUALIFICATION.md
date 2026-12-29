# M20 獨立實機資格核對

[控制端核對程式](../../scripts/m20_qualification.py)每次從原封產品與原始實測重新計算資格。它不接受先前的結果 JSON 作為通過依據，不會執行證據中的程式、簽署發行或更改通道。

## 輸入

先完成[本機交付核對](M20_READINESS.md)和[獨立實機登記、見證與匯入](M20_INDEPENDENT.md)。控制端使用 Python 3.11 以上，完整實機複驗需要在該 Python 的隔離模式中可用的 `cryptography`。保留整份原始驗收目錄、原封包和管理端登記庫。下列欄位由受信任的管理者設定。示意路徑須改成本機絕對路徑，摘要為 64 位小寫十六進位。

```json
{
  "source": "D:/qa/candidate",
  "manifest": "D:/qa/checked.json",
  "manifest_sha256": "<本機實測清單摘要>",
  "inventories": {
    "windows-x64": {"path": "D:/qa/producer/windows-x64.json", "sha256": "<Windows 建置機清單摘要>"},
    "linux-x64": {"path": "D:/qa/producer/linux-x64.json", "sha256": "<Linux 建置機清單摘要>"}
  },
  "editor_gpu": {"path": "D:/qa/candidate/lamp-gpu", "sha256": "<路燈實測 report.json 摘要>"},
  "store": "D:/control/field-ledger",
  "policy": "D:/control/policy.json",
  "policy_sha256": "<獨立核准的實機政策摘要>"
}
```

`source` 下必須有 `packages/index.json`、八件原封產品和該版驗收證據。原封索引必須符合呼叫端指定版本。清單包含內附專服的編輯器時，依[封裝驗收](M20_VERIFY.md)核對全部 40 項及兩端串流。`editor_gpu` 只為附加的本機編輯器圖形實測，可省略。若只診斷本機作業，可同時省略 `store`、`policy`、`policy_sha256`。這種模式必定缺少實機資格，三者只提供部分會拒絕輸入。

## 重驗

```powershell
python -B -X utf8 scripts/m20_qualification.py --index "$source/packages/index.json" --index-sha256 $indexPin --inputs $controllerInputs
```

輸入檔僅提供原始資料位置和固定摘要。管理端從獨立來源確認索引摘要、實機政策與原始驗收清單，不能採信測試者隨附的信任設定。每次呼叫在隔離的 Python 程序中載入同一份控制端程式，重新檢查各格最後匯入的收據、外機與審核人的分離簽章、挑戰碼、前後環境、同版封裝和原始回覆。核對失敗不得退回較早收據。

八格各需要可追溯到同平台與產品的獨立收據。挑戰、會話證明、執行紀錄與審核紀錄不能重用。兩平台的玩家與編輯器另要求合計六條獨立硬體圖形路線，Windows 各需 D3D12 和 Vulkan，Linux 各需 Vulkan。這裡只統計獨立實機收據中的硬體路線。即使本機可見 GPU 或本機與外機加總湊足六條，也不會補上外機缺件。WSL、共用建置機、軟體繪圖、已知本機會話或缺少授信均無法取得資格。

### 需要額外重驗的操作

八格乾淨主機與六條硬體路線齊備後，仍需以下原始資料。驗收端只取已核准實機的最新執行，沒有額外的「已通過」輸入旗標。

| 項目 | 必要原件與核對範圍 | 缺件代碼 |
|---|---|---|
| [跨實機連線](M20_FIELD_NETWORK.md) | 使用兩平台玩家與專服的四張收據。重驗每組雙端現場執行、獨立複核簽章與原生協議。Windows、Linux 各作為專服連兩種平台的玩家，四組各要不同證明。即使同平台也需要不同實體機器 | `independent_network_unverified` |
| [互動視窗](M20_FIELD_EDITOR.md) | Windows、Linux 原封編輯器各自完成視窗選取、縮放和平移，重驗畫布及操作紀錄，並與同一輪簽署清單比對 | `interactive_editor_viewport_unverified` |
| [編輯器串流](M20_FIELD_EDITOR.md) | 內含專服的版本還要求兩端各自在獨立主機上使用原封內附專服，比對玩家與觀眾三步串流、終點狀態及關閉紀錄。這項測試和跨實體機網路分別計算 | `independent_editor_stream_unverified` |

舊收據可保留原有的環境與操作範圍。缺少擴充檔案、舊客戶端不支援所需協議，或跨機收據已被更新，都必須依上述對應流程補測。單獨改寫舊收據、重用本機回送或只變更報告的阻擋清單不會取得資格。外部發行授權及簽署由交易層另驗，其餘未解的必要阻擋都會使資格檢查失敗。

## 結果

- 結束碼 0 代表獨立實機資格核對通過。1 代表有缺件或實測未通過，保留八格與阻擋原因。2 代表輸入、執行環境或核對過程無法驗證。
- `b3d.qualification.1` 的 `receipts` 按平台和產品排序。每格列出 `artifact_id`、`verified`、`challenge`、`proof`、`run_sha256`、`review_sha256` 和實際外機圖形路線。未授信的格子沒有可用的執行摘要及路線。缺件或不一致會列入 `blockers`。
- 交易端呼叫 `verify(index, inputs)`，必須檢查 `qualified is True`，遇到 `ValueError` 也應阻擋。由外部簽核流程鎖定政策與清單，並用 `m20.digest(result)` 綁定本輪核對結果。`readiness_sha256` 是對重算後的完整矩陣採用相同規範序列化得到的摘要，和存檔縮排後的 SHA-256 不同。
- 本結果只證明所列實機工作流。發行權、簽發與通道交易各自處理。單獨一份 `qualified=true` 沒有發布權限。

執行 `python -B -X utf8 -m unittest tests.test_m20_qualification` 可重跑輸入邊界與收據檢查。八格合成資料僅測試結果彙整。若有 Headland 原始資料，會另以兩平台本機資料作反例，沒有原件則明示略過。
