# M19 試玩與候選驗證

要從一個小型原生修改開始，可用[獨立避障研究套件](M19_SCORER_KIT.md)。[分步範例](../../examples/scorer/README.md)只改行人接近障礙物時的懲罰係數。先讀取差異，另一次呼叫才編譯核准的候選。試驗會對比原版和候選各自的速度與重播結果。避免把此處的候選識別碼拿到其他工作空間使用。

[Windows 完整宿主實測](M19_FULL.md)中，記憶體統計查詢候選已通過 24 局試玩、12 個跨領域案例和單、雙世界的配對量測，並完成私人預覽切換與回退。此結論只適用於該次受測的候選與環境。[Linux 實測](M19_LINUX.md)的完整宿主仍為探索驗證，有序搜尋通過的是獨立碰撞測例。要在原封編輯器外建立研究目錄，請看[來源套件](M19_AUTHORING.md)。

[多世界試玩與續跑](M19_SCALE.md)另有 65 個世界的分頁結果。下方保留先前候選與各次實驗的判定，便於查核。

[候選試玩矩陣](M19_MATRIX.md)已完整重建與獨立複驗，涵蓋兩世界、三種子與十八局完整無視窗宿主試玩。各組基準和候選軌跡一致，六組之間的位置軌跡不同。163 份來源及 Blender 執行檔、版本鎖前後摘要相符。跨領域驗證仍未定。

用 [M19 玩家試玩](M19_PLAYER.md) 檢查燈塔路線、雨天卡點及兩位玩家競逐鑰匙。要修改遊戲來源，先讀 [M19 來源與建置](M19_SOURCE.md)。以下示範如何分派試玩、取得可驗證的候選，再回退到基準。支援程度見本頁末的驗收表。

## 從另一個終端接手六局

先建置含 `play`、`trial` 的遊戲宿主。多人套件另需 `network`。使用已初始化的工作空間，執行下列 PowerShell。若使用現有工作空間，把 `$ws` 換成其路徑，跳過初始化。

```powershell
$ws = Join-Path $env:TEMP ("m19-" + [guid]::NewGuid().ToString("N"))
python -m b3d workspace init coast --path $ws --json
function Invoke-TrialCommand($Operation, $Targets, $Params, $Options = @{}) {
    $cmd = @{
        protocol = "1.0"
        request_id = [guid]::NewGuid().ToString("N")
        workspace = $ws
        branch = "main"
        operation = $Operation
        targets = @($Targets)
        parameters = $Params
        options = $Options
    }
    $reply = $cmd | ConvertTo-Json -Depth 15 -Compress | python -m b3d execute --stdin --json | ConvertFrom-Json
    if (!$reply.success) { throw ($reply.error | ConvertTo-Json -Depth 8) }
    $reply.result
}
$plan = Invoke-TrialCommand game.trial.plan @("harbor","orchard") @{
    suite_id = "lighthouse_route_v1"
    policy_id = "driver_rules_v1"
    seeds = @(7,11,19)
    budget = @{max_instances=2; max_ticks_per_case=36000; max_wall_seconds=600}
}
$plan.items | Select-Object trial_plan_id,trial_id,world_id
$job = Invoke-TrialCommand game.trial.run $plan.items.trial_plan_id @{} @{async=$true}
$job.task_id
python -m b3d task get $job.task_id --workspace $ws --json
Invoke-TrialCommand game.trial.inspect $plan.items.trial_id @{limit=1;cursor=0}
```

移交工作空間、分支、`task_id` 和各世界的 `trial_id`。另一終端可用同一函式和 `$ws` 執行最後兩項。逐頁查詢時，每個世界從自己的 `next_cursor` 接續。要撤銷某局，執行 `game.trial.revoke`，以該局的 `trial_id` 為唯一目標，`attempt_id` 使用該局仍在執行的 `cases[].active`。已發布或已撤銷的嘗試會回 `REVISION_CONFLICT`。撤銷後工作者仍可完成當前程序，其輸出不會發布，下一次從頭執行。取消整批後，重新提交相同完整計畫可繼續未發布的局。

每批共用一個執行緒池，整批同時執行數取 `max_instances`、`cpu_slots`、可用邏輯 CPU 及記憶體估算可容納數的最小值。每局以 96 MiB 估算，不是作業系統的硬限制。`storage_bytes` 限制保留的案例輸出，儲存不足時僅保存缺件理由。成功的任務仍可能含失敗或未定的案例。覆蓋率只含該套件明列事件，沒有視覺評分。

## 重新驗證隔離研究

```powershell
& .\scripts\build_m6.ps1 -EnvironmentOnly
python scripts/m19_accept.py
```

腳本在 `.runtime/m19/candidate-*` 下建立兩個新工作空間。它自行授權腳本所產生的固定補丁，僅在新工作空間內切換預覽。完整建置、門檻報告與原始輸出根據識別碼存於各工作空間的 `.b3d/game/<分支摘要>/trial`。驗收摘要為 `acceptance.json`。已執行 `python scripts/m19_candidates.py` 時，可把該腳本印出的資料夾傳入 `python scripts/m19_accept.py <資料夾>` 複驗。

`collision_v1` 搭配 `sweep_v1` 與 `modules=["trial"]`，專門檢查等距薄牆的一維連續碰撞時間。基準逐牆查詢，候選用有序搜尋縮小範圍。反例包含正向高速穿越、反向掃掠、移動牆面、卸載、零相對速度及邊界起點。獨立裁判由位置直接算出命中時刻，容差為 1e-12。先檢查漏碰，再使用 10 對交錯啟動的獨立程序，每輪保留實測峰值工作集、含啟動總時間、暖機 96 次後的查詢 p95 與吞吐量。依程序對重抽 10,000 次，種子 1906。p95 比值中位數區間上界須小於 0.95，所有峰值比值均須不超過 1.05。任何樣本不足或時間耗盡都不能通過。

`game.research.validate` 會將原始輸出、來源、工具鏈、依賴和重現參數綁到候選。每次重新驗證都會使前次資格失效。`game.trial.compare` 只配對試玩，不會授予資格。通道切換前必須具備本機工作空間的寫入權和候選執行授權。程序的 `B3D_RESEARCH_GRANTS` 可分別啟用 `promote`、`rollback`，以逗號分隔。這是針對受信任的本機工作空間設計的操作開關，無法隔離同一 OS 帳號下的惡意程式。通道只影響該分支之後的試玩計畫。舊計畫、舊局及其存檔維持原鎖。

## 驗收邊界

獨立碰撞查詢的預覽資格只對這個實驗有效，不能作為完整 M9 物理引擎、正式遊戲或 M20 發行的通過證明。一般核心補丁可執行同輸入及閉環試玩，未收齊跨領域反例與效能證據時維持未定。未實作不同平台的容差重播、GPU 影像池、離線分區生成器鎖或不受信任原生程式沙箱。

## 本機驗收紀錄

Windows x64 10.0.26200、Python 3.11.9、MSVC 14.44.35207、Windows SDK 10.0.26100.0。靜態檢查 `python scripts/check_m19.py` 通過 17 項 CLI 範例與未知欄位拒絕、5 個門檻判定。以下是原生執行證據。驗收產物位於本機 `.runtime/m19`，新執行會產生新的資料夾及識別碼。

| 條目 | 實際驗證 | 證據 |
|---|---|---|
| A01 | 無模型規則與外部 CLI 各在 5,207 tick 完成六個檢查點，兩局獎勵各一次，逐 tick 一致。 | [原生玩家驗收](M19_PLAYER.md) |
| A02 | 燈塔及獨立碰撞套件各啟動兩世界三個種子，提交程序退出後撤銷一次執行租約。各七次嘗試、六份唯一結果，峰值兩局。 | `island-59hyc3x8/results.json` 和 `candidate-z_y9fut_/acceptance.json` 的 A02 |
| A03 | 跨工作空間重播雨天卡點。原紀錄 403 tick、最短已驗證前綴 119 tick，變更首次移動能定位 tick 3 的 `position_m`。 | `island-qnewg2t5/results.json` 的 A03 |
| A04 | 本機權威模擬中兩人同 tick 競逐唯一鑰匙，alice 成功，bob 被拒。重連後跨程序重播一致，外部寫入零次。首次因輸入欄位不符合 M15 規格而失敗，修正後重驗通過。 | `island-qnewg2t5/results.json` 的 A04 |
| A05 | 外部 CLI 重用分析工具，拒絕未信任內容。記憶體核心和完整無視窗宿主各自觸發預期編譯錯誤，再用新計畫成功隔離重建。基準、候選固定輸入、候選閉環皆在 5,207 tick 完成燈塔路線，狀態逐 tick 一致，獎勵各一次。154 個來源檔及 Blender 執行檔與版本鎖摘要不變。跨領域驗證仍未定，未授予切換資格。 | [重現方式及邊界](M19_SOURCE.md)、`tmpual5dq6f/` 和 `tmptfuhgge0/` 的 `report.json`、`cli.jsonl` |
| A06 | 漏碰版 p95 比值中位數 0.0682，3,954 筆命中錯誤，拒絕。短測版零錯誤但只有兩對，維持未定。合格版十對零錯誤，p95 比值中位數 0.0741，區間 [0.0690, 0.0787]，最高峰值工作集比 1.011 以下。 | `candidate-z_y9fut_/acceptance.json` 的 A06，三版 `primary-*-report.json` 含原始輸出及摘要參照 |
| A07 | 缺授權和過期資格分別拒絕。兩個同帳號並行呼叫者只有一次提交成功，另一個得到 `REVISION_CONFLICT`。回退後舊結果摘要一致，新六局均按基準執行。比較六對無狀態或 tick 差異。 | `candidate-z_y9fut_/acceptance.json` 的 A07 和 `pair-check.json`，新腳本將後者合入 A07 的 `comparisons` |
| A08 | 另一工作空間重建同來源，工具鏈與依賴一致，重新驗證通過。暫時移走原始量測後採用回 `PLAN_EXPIRED` 並列缺件摘要，已還原測試檔案。 | `candidate-z_y9fut_/replica-good-report.json` 和 `acceptance.json` 的 A08 |

合格實驗來源摘要為 `a8600087a1d8a425119df4836d1b70188a7dbf8ad7de5b41836a9bc8026911fa`。為驗過期資格，預覽前另做第二次十對試驗，`validation-02631c16badb498793a7705eb643b573` 的比值區間為 [0.0535, 0.0778]。副本 `validation-1c0d9a6009f845688d268a12c3fb87f8` 為 [0.0712, 0.0772]。這是共用開發機上的微基準結果，未測整體遊戲並行效能。
