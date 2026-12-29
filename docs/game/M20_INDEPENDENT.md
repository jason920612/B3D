# M20 外機登記與複驗

由驗收管理端執行 [m20_independent.py](../../scripts/m20_independent.py)，需要 Python 3.11 以上與支援 Ed25519 的 `cryptography`。每次只驗一台機器上的一種原封產品。八格是四種產品各跑 Windows x64 及 Linux x64。共用開發機、WSL、單份主機清單及合成測試皆不計入。這個流程不啟用發行通道。

## 事前建立可信資料

管理者從可信來源另取版本索引、原封產品、索引的 SHA-256 與核准過的採集工具。在現場確認機器及執行人員身分，事前透過[主機量測](M20_MACHINE.md)取得實體外機及每台建置機的清單與摘要。每份清單執行以下指令。

```powershell
python -B -X utf8 scripts/m20_independent.py identity $inventory $inventoryPin
```

環境摘要涵蓋平台、作業系統、CPU、記憶體、GPU 和程式庫，可找出相同組態及漂移。相同機型可能撞上相同組態，換驅動也可能改變摘要。它不能證明實體身分。管理者另行核對每台機器專用的簽章公鑰和獨立審核人的公鑰，將所有建置或共用主機輪廓放入排除清單。下例為格式示意，尖括號須替換為 64 位小寫十六進位資料。公鑰是 Ed25519 原始 32 位元組。

```json
{
  "schema": "b3d.field-policy.1",
  "reviewer_public_key": "<獨立審核人的公鑰>",
  "excluded_identities": ["<Windows 建置機輪廓>", "<Linux 建置機輪廓>"],
  "machines": {
    "desk-a": {
      "platform": "windows-x64",
      "identity_sha256": "<已登記實機輪廓>",
      "runner_public_key": "<該機專用公鑰>"
    }
  }
}
```

管理端保管政策檔、獨立核准的政策 SHA-256 與專用登記目錄。禁止從回傳目錄採信政策、公鑰、驗收資料庫、索引或其信任摘要。登記目錄應位於有存取控制的本機磁碟，整體備份，避免還原過時副本重複授信。共用同一份登記庫才能排除跨批重播。兩種簽章均由受控的外部簽署工具完成，程式只取公鑰。即使數位簽章有效，仍須信任事前身分查核和現場見證。若簽署權實際由同一人掌握，或無法確認現場環境，就不應簽署或授信。

## 發出挑戰與執行

以下變數由管理端指定。`$store` 是專用目錄，`$index` 是原封套件旁的 `index.json`，`$policyPin` 和 `$indexPin` 由不同於回傳檔案的可信來源提供。

```powershell
$common = @('--store', $store, '--policy', $policy, '--policy-sha256', $policyPin,
            '--index', $index, '--index-sha256', $indexPin)
python -B -X utf8 scripts/m20_independent.py issue @common --alias desk-a --product player
```

保存輸出的 `request` 和 `request_digest`。每次產生新挑戰，預設 48 小時內完成執行、審核與匯入，可用 `--valid-hours` 指定 1 至 720 小時。執行端依指派的 `alias`、`challenge`、`mode`、平台及索引摘要，選擇[玩家和專服](M20_FIELD.md)或 [SDK 和編輯器](M20_HOST_TOOLS.md)的收集器。時鐘應先同步到 UTC，前後量測必須在同一輪內。

只傳回 `before.json`、`after.json`、`run.json`、完整的 `host/evidence/` 及執行端附上的 `run.sig`。後者是對 `run.json` 原始位元組所作的 64 位元組二進位 Ed25519 分離簽章。不要重排 JSON、變更換行或另加產品目錄。原始證據含路徑、裝置與模組，只能交授權驗收人。

## 獨立審核與匯入

管理端使用同一組參數，`$bundle` 指向收到的當輪目錄。

```powershell
python -B -X utf8 scripts/m20_independent.py review-template @common --bundle $bundle
```

通過執行端簽章、前後清單、時間、索引、封裝和原始資料檢查後，才產生待審 JSON。獨立審核人核對挑戰、原請求摘要、原始 `run.json` 摘要及執行者所使用的機器，逐項確認實體外機、乾淨帳號、原封產品、前後同機、連續見證及指定公鑰。產品額外條件如下。

| 產品 | 需見證的環境與結果 | 複驗的資料 |
|---|---|---|
| player | 離線、無創作工具依賴、硬體播放 | 5,207 步返港、存讀、每個後端的回放與含挑戰值的畫面 |
| server | 無 GPU、無顯示及音訊服務 | 六組帶挑戰值的請求和回覆、拒絕錯版、兩個世界、程序模組與關閉 |
| sdk | 僅原封 SDK 和工具鏈，實際編譯原生模組 | 九組原生回覆、兩份模組、錯版拒絕及復原 |
| editor | 無 Blender，實際編輯範例和硬體播放 | Tk 編輯、CLI 讀回、各後端四張燈光對照 |

Windows 玩家及編輯器均要求 D3D12 和 Vulkan，Linux 要求 Vulkan。裝置須有驅動紀錄並與現場量測名稱吻合。若系統只列 PCI 編號，無法對應實際裝置，保留未驗狀態。

只有逐項見證後才可將對應的 `confirmations` 勾為 `true`，填入 `reviewed_at` 的 UTC 時間（例如 `2026-12-29T10:15:00Z`）和 `decision` 的 `approve`。以 UTF-8 無 BOM 儲存為 `$bundle/review.json`。審核人獨立簽署此檔原始位元組，將 64 位元組二進位簽章放在 `$bundle/review.sig`。任何缺項均停止匯入。

```powershell
python -B -X utf8 scripts/m20_independent.py import @common --bundle $bundle
```

成功回傳收據，並保存受驗副本。相同挑戰、相同會話證明、同一報告或審核重送都拒絕。登記或匯入錯誤回傳 2。中斷後若遇到 `field_destination_exists`，先保留現場，核對登記庫和副本，再以新挑戰重跑。不要覆蓋已保存的資料。

## 逐格重新核對

在[本機核對命令](M20_READINESS.md)附加 `--independent $store $policy $policyPin --require-independent`，並提供兩平台建置機的清單與摘要。程式以當前版本每格最後一次成功匯入的副本重新驗簽、複核原始證據，排除建置機輪廓、已知本機玩家及專服會話，並比對玩家任務結果。失效時不退回較舊紀錄。切換政策後須依新政策重新登記。

`items[].independent_issues` 說明缺項或錯誤，`independent_receipt` 只出現在通過的格子。八格均符合才能取得 `clean_host_verified`。這個欄位只代表原有實機範圍。若要連同額外操作複驗，請在簽核前依[編輯器視窗與串流](M20_FIELD_EDITOR.md)指引收集 `host/evidence/editor-extra/`，一併納入當輪 `SHA256SUMS`。再以已匯入的玩家和專服收據執行[跨實機配對](M20_FIELD_NETWORK.md)。更換收據後，要針對受影響的配對重驗。

`--require-independent` 只有在 `checks.independent_requirements_complete` 為真且本機核對通過時才回傳 0。此條件包含八格授信、獨立硬體路線、跨實機四種網路組合、兩端互動視窗及原封編輯器附專服時的兩端串流。缺少任一項回傳 1。可從 `independent_network_issues`、`checks.independent_network_routes`、`checks.independent_viewports_observed` 和 `checks.independent_editor_streams_observed` 查閱狀態。只讀本機資料或省略此旗標仍可檢視舊範圍。發行簽署和外發核准另驗。

可用 `python -B -X utf8 -m unittest tests.test_m20_independent tests.test_m20_readiness` 重跑協議與本機核對測試。合成簽章僅在測試暫存目錄使用。若有 Seawall 的四份原生實錄，另核對已知摘要、實際指令與錯挑戰拒絕。缺少實錄時明示略過。兩端專服均可讀，Windows 玩家通過 D3D12 和 Vulkan，Linux 玩家使用 llvmpipe，硬體判定回報 `field_vulkan`。這四份實錄來自開發機與 WSL，均以 `field_not_independent` 拒絕，沒有獨立機器通過。
