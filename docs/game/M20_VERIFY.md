# M20 本機實測證據核對

使用 `game.release.verify` 可以逐格核對本機候選的實測紀錄，不執行包內程式，也不會執行報告內的命令。CLI 會將成功或失敗的驗證報告保存到該分支的發行歷史，驗證本身不切換通道。

## 由 CLI 驗證

以已完成封裝的工作空間為起點。`$ws` 指向工作空間，`$rid` 為 `game.release.build` 回傳的發行識別碼，`$evidence` 為含 `checked.json` 與 `packages` 的本機目錄，`$pin` 為事先固定的清單 SHA-256。相對路徑以工作空間為根，不接受網路路徑及 `..`。以下以入口世界 `coast` 示範，多世界組須給出完整目標。

```powershell
python -m b3d schema game.release.verify --json
python -m b3d game release verify coast --workspace $ws --release-id $rid --evidence-dir $evidence --evidence-manifest-sha256 $pin --json
python -m b3d game release inspect coast --workspace $ws --release-id $rid --section reports --limit 10 --json
```

不指定 `evidence_dir` 時沿用逐檔封裝驗證，`items[].machine` 保持 `unverified`。可只指定目錄，結果會顯示 `pinned=false`。只提供摘要未指定目錄時回 `INVALID_ARGUMENT`。查閱歷史與繼續翻頁的方式見[發行查詢](M20_INSPECT.md)。

指定目錄後，`result.report.items` 分開列出工作空間封裝的 `archive` 與證據的 `machine`。完整的證據核對結果在 `result.report.evidence`，包含 `complete`、各格綁定和摘要。若證據不完整，CLI 回 `EXECUTION_FAILED`，可從 `error.details.report` 讀回同一份完整失敗報告。該版最新校驗會標記 `preview=false` 並列出 `local_evidence_incomplete`，不能沿用舊驗證切換預覽。若要補件後重試，請重新驗證，使用新的冪等鍵或省略該鍵。

## 確認證據與版本

以 `scripts/m20_preview_report.py` 產生的 `checked.json` 為證據清單，傳入其所在目錄及已固定的發行索引。第三個引數接受呼叫者事先保存的 `checked.json` 原始位元組 SHA-256。只有給定且相符才回 `pinned=true`，不相符時停止讀取其他檔案。根據同一份未簽署清單即時計算的摘要只能檢查後續讀取是否變動，不能證明簽發者身分。

若只需讀取證據而不寫入發行歷史，可直接使用 `b3d.m20_evidence.verify(evidence_dir, index, evidence_manifest_sha256=None)`。以下示範使用已驗收的 beacon 本機副本。其他候選應替換資料夾，使用對應的索引和先前固定的摘要。

```powershell
@'
import json
from pathlib import Path
from b3d.m20_evidence import verify

root = Path(".runtime/m20/beacon")
index = json.loads((root/"packages/index.json").read_bytes())
pin = "fab1856eed8b70976885a6a3172545334d4c9f4f5e459728470a32eaa30aa10d"
report = verify(root, index, pin)
for cell in report["items"]:
    print(cell["platform"], cell["product"], cell["machine"], cell["issues"])
print("complete", report["complete"], "stable", report["stable"])
'@ | python -
```

固定的 `release_id` 由發行索引內容計算，`index_sha256` 包含索引自身的識別碼。`manifest_sha256` 是實測清單的摘要，與包內 `manifest_digest` 不同。輸出 `evidence_sha256` 列出核對時讀取的相對路徑和檔案摘要，`bindings` 記錄對應包內的執行檔、著色器等摘要。

## 需要保留哪些檔案

請保留完整的驗收目錄結構。所有 `checked.json` 的 `evidence_sha256` 項目都會核對原始檔案摘要。附加報告只做摘要核對，下列案例另檢查內容。只接受已知報告位置和主機測試的固定檔名，不從報告的 `argv`、`path` 或 `cwd` 開啟檔案。拒絕連結和重新解析點。單份報告或主機原始輸出上限為 16 MiB，封裝依索引大小核對。

| 案例 | 逐項核對 |
|---|---|
| 全部八格 | 比對 `packages/index.json` 與指定版本，重新讀取各自的 ZIP 或 tar.gz，確認外層封裝摘要、內容分塊、清單、授權附件、包內各檔摘要和世界鎖。另核對 `archive-check/archive-report.json` 兩份重封裝與移除授權、修改內容的故障紀錄 |
| 玩家 | `host-win`、`host-linux` 的 `SHA256SUMS`、原始輸出、`binaries.txt` 及玩家清單。另核對 `route-*/report.json` 的任務摘要、圖形後端、回復結果及對應的 Vulkan、Windows D3D12 擷取圖 |
| 伺服器 | `host-server-win`、`host-server-linux` 的原始輸出、執行檔及伺服器清單。雙世界步數為 12 與 0，握手不同須被拒絕 |
| 玩家與伺服器共用 | `trace-windows`、`trace-linux` 的 `report.json`，`evidence/headless-windows.json`、`headless-linux.json` 和 `headless-cross.json`。比對玩家、網路用戶端及伺服器執行檔、握手、四種平台配對和無媒體依賴檢查結果 |
| 編輯器 | `lamp-win`、`lamp-linux` 的報告、修改前後 BMP，核對包內宿主、玩家、路燈來源、編輯及光度檢查結果。兩平台的編輯器宿主在封裝內都叫 `.runtime/game/build/b3d-game.exe` |
| 內含專服的編輯器 | `evidence/editor-stream-windows.json`、`evidence/editor-stream-linux.json`。各自比對宿主、內含專服和同平台獨立專服，核對六欄交握、玩家與觀眾的第 1 至 3 步，以及最後一步的套用、畫面可見狀態與伺服器摘要相同，並確認專服關閉 |
| SDK | `sdk-windows`、`sdk-linux` 的 `report.json`，比對完整封裝紀錄、SDK 執行檔、兩個測試模組及成功和拒絕指令的退出順序 |

Headland 起，只要任一編輯器原封包內含專服，兩端都必須包含對應平台的專服和串流報告。這類交付要求 40 份清單項目，刪掉兩份串流報告也不能退回舊版規則。舊版沒有內含專服時仍可核對原有 38 份清單。`items[].editor_stream` 的 `local_editor_loopback` 只表示本機回送，沒有證明獨立外機或跨實體網路。

## 如何判讀

每個平台與產品對應一格。缺少必要檔案或清單項目回 `machine=missing`，摘要不符、欄位錯誤或案例結果不符回 `machine=mismatch`。每格的 `issues` 會指出檔案和受影響檢查。根清單或發行索引不符會阻擋所有格。附加報告若缺件或摘要不符，也列於頂層 `issues`。

必需項通過時每格只標記 `machine=local`。八格完整且頂層沒有問題才有 `complete=true`。這一層不認證機器是否隔離、報告是否由可信實體簽署或是否有散布權。即使報告自行宣稱乾淨機器也維持 `clean_host_verified=false`、`stable=false`。Windows 與 WSL 共用硬體，不可據此宣稱兩台獨立機器驗收完成。

## M20-A05 重驗

從專案根目錄執行下列命令。使用已由封裝驗收確認的 `checked.json` 摘要，在新的暫存工作空間建立一筆本機 preview 事件。每次只變更暫存副本，原始包和既有通道均不寫入。

```powershell
python scripts/m20_channel_faults.py .runtime/m20/beacon --manifest-sha256 fab1856eed8b70976885a6a3172545334d4c9f4f5e459728470a32eaa30aa10d --output .runtime/m20/channel-recheck.json
```

本次報告為 `.runtime/m20/repro-faults-final.json`，SHA-256 為 `c119f089fee982ad47fa8823177370344b899bfc5923078a7f68116b3367737d`。移除 nlohmann 授權、修改 Windows 玩家執行檔、缺少 Linux SDK 實測報告均使驗證失敗。前兩例在嘗試切換前已經還原正確壓縮包，仍無法沿用更早的成功驗證。第三例七格為 local、一格為 missing。三例均拒絕 preview 和 stable 切換，歷史摘要保持不變。stable 本來就禁止切換，不能以此推論已具備正式簽核或線上通道。

執行 `python -m unittest tests.test_m20_evidence -v`。本機 beacon 發行索引 `17b4d51a1b7a5f2178ea390d7e80e369f1bf8f33bd3a8f33aae17f1ca42219b3` 已核對 202 份檔案，八格均為本機證據。臨時副本移除 Linux SDK 報告後，僅該格缺件。另在副本更換 SDK 摘要並重算清單、損壞 Windows 編輯器封裝、改變 Windows 伺服器執行檔清單和 Linux 路燈報告，能定位四格不符。另核對根清單缺失、越界路徑與錯誤摘要。缺 beacon 時跨平台案例會明示略過。

三項測試均已通過。CLI 案例使用新的臨時工作空間，依序驗證舊式呼叫、完整證據及缺少 Linux SDK 報告的失敗情境。三份報告均能從 `inspect` 讀回，最後一次失敗後 `promote` 被拒，通道歷史仍為空。
