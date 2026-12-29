# M20 多群組世界批次

[本機 CLI](../../b3d/m20_fleet.py) 讓任意可控制子程序的 AI 使用一份受信任的專服發行包，建立多個世界、推進全部或指定子集、逐頁讀回進度。世界總數不受單一專服的 32 個實例上限約束。實際規模仍取決於磁碟、處理器、記憶體和 SQLite 容量。

每一組有獨立資料根及檢查點。專服依工作量啟停，每一批只推進指定世界。組內未選世界會重開、保留原步數並一併停服。這個 CLI 適用於預設海島的離線批次模擬。持續連線、玩家操作、排空交接及版本切換請用[專服管理器](M20_HANDOVER.md)。兩者不要共用資料根。

## 一次管理 65 個世界

使用 Python 3.11 以上，在原始碼目錄執行。索引、獨立取得的可信索引 SHA-256 和同平台原封專服壓縮檔必須來自同一發行版本。索引及壓縮檔放在同一資料夾，以不含連結及上層跳轉的絕對路徑指定索引。請在一般使用者的本機私人目錄操作，環境變數由管理者提供。Linux 請使用可保留鎖和執行權限的原生磁碟，資料根限目前帳號存取。Windows 請由管理者限制目錄權限。

```powershell
python -B -m b3d.m20_fleet capabilities
$root = Join-Path $HOME 'b3d-fleet-01'
$base = @('-B','-m','b3d.m20_fleet','--root',$root)
$job = python @base init --index $env:B3D_INDEX --index-sha256 $env:B3D_INDEX_SHA256 --count 65 --workers 2 | ConvertFrom-Json
if (-not $job.success) { throw $job.error.message }
$release = $job.result.release_id
$step = @('run','--expected-release-id',$release,'--ticks','3','--key','coast-01')
python @base @step --max-groups 1
python @base inspect --key coast-01 --limit 13
python @base @step
python @base inspect --key coast-01 --cursor 13 --limit 13
python @base run --key west-01 --expected-release-id $release --ticks 2 --target world-0 --target world-64
python @base inspect --cursor 64
```

`init` 固定世界清單、發行 ID、索引摘要及同平台專服。上述操作生成 `world-0` 到 `world-64`，共三組。前兩次 `run` 共推進每個世界 3 步，最後只有第一與最後一個世界到第 5 步。

改用自訂 ID 時，建立另一個新根，用 `--stdin` 取代 `--count`。每行是一個 UTF-8 JSON 字串。ID 由一個英文字母或數字開頭，只含英數字、底線、點和連字號，最多 96 字元。按首次出現順序分組，重複 ID 合併。輸入不必一次讀入記憶體。

```bash
printf '%s\n' '"east"' '"west"' '"east"' '"north"' |
  python3 -B -m b3d.m20_fleet --root "$HOME/b3d-fleet-02" init \
    --index "$B3D_INDEX" --index-sha256 "$B3D_INDEX_SHA256" --stdin --group-size 2 --workers 1
```

## 跨終端派送、續跑與取消

- `--group-size` 每組 1–32 個世界，預設 32。`--workers` 每根同時派送 1–32 組，預設 2。各組以相同的原生專服檔案啟動獨立權威程序。每個子命令均重驗執行檔摘要。
- `run` 使用 `--key`、`--expected-release-id` 和 `--ticks`，每次 1–3,600 步。預設選擇全部世界，指定多個 `--target` 可分批選取子集。缺少目標時回 `NOT_FOUND`，不建立半份任務。發行不符回 `REVISION_CONFLICT`。
- 先記下操作鍵，再發出請求。針對相同的目標集合及步數重送同鍵請求，只續做尚未發布的群組。可更換 `--max-groups` 限制這次嘗試的群組數。全選與列舉子集有不同的請求身分。鍵被不同請求使用時回 `IDEMPOTENCY_CONFLICT`。
- 一個根同時一個派送控制器，多個讀取者可並行。另一派送者遇到 `WAIT_TIMEOUT` 時可再次嘗試。若新鍵與未完成工作共用任一群組，先續跑舊鍵或取消剩餘工作。非重疊群組可直接使用新鍵。
- `inspect` 讀取全部世界最新提交的步數。`inspect --key coast-01` 讀取這次工作各目標的已提交步數、狀態和錯誤，後續工作的步數不覆蓋這份紀錄。每次讀取 1–1,024 筆，將 `next_cursor` 原值傳入下次 `--cursor`，直到為 null。每頁反映其查詢時刻，跨頁期間工作仍可前進。
- `cancel --key coast-01 --expected-release-id <發行ID>` 可從另一個終端執行。取消與發布以 SQLite 交易順序決定結果，已完成者保留。已開始的原生運算可能要等當批結束才停止，取消成功後未提交的結果不得再發布。需另開新鍵才可繼續推進取消的目標。

## 失敗與復原

檢查 `result.status` 及 `succeeded`、`pending`、`failed`、`cancelled` 計數。正常分頁尚未完成會得到 `success=true` 和 `status=partial`。部分群組失敗且已有成功項時傳回結束碼 8 和 `PARTIAL`，全無成功則為 7 和 `EXECUTION_FAILED`。計數位於 `error.details`。用 `inspect --key` 逐目標查看錯誤。派送中的目標在提交前仍為 `queued`，失敗重試中維持 `failed` 至交易完成。

每組以資料庫中上次核對過的原生檢查點為起點。子程序必須完成交握、步數比對、停止與寫入，才能將新檢查點和這組所有目標的結果同時提交至 `fleet.db`。若控制器中斷，重送同鍵會先清理該群組未完成的本機權威，再從已提交的版本重算。這保證已發布的世界進度不重複計步，計算本身可能重跑。未提供全世界原子交易、長駐遠端管理或硬體斷電保證。

保留整個根目錄，包括鎖、版本與私人狀態，勿手改 `slot-*` 或從外部控制這些專服。取消不會回收歷史紀錄。需要新發行版本或新世界集合時，建立新的根目錄。

## 量測範圍

[雙平台專服實測](M20_FLEET_TEST.md)使用 65 座世界，驗證兩個權威同時啟動、群組部分失敗、兩個終端同時發出請求、發布前中斷與取消後的重送。

Windows 在 Seawall `489a94d4` 原封專服建立 10,001 筆世界清單、313 個群組。只選第一與最後一座，實際啟動第 0 及第 312 組，將兩個目標各推進 1 步。同鍵重送派送 0 組。以每頁 1,024 筆逐一核對十頁，兩個目標都是 1，其餘 9,999 個均為 0。這是大量清單與稀疏操作驗收，未同時載入萬座世界。

```powershell
$base = @('-B','-m','b3d.m20_fleet','--root',(Join-Path $HOME 'b3d-fleet-large'))
$job = python @base init --index $env:B3D_INDEX --index-sha256 $env:B3D_INDEX_SHA256 --count 10001 --workers 2 | ConvertFrom-Json
if (-not $job.success) { throw $job.error.message }
$edge = @('run','--key','edges','--expected-release-id',$job.result.release_id,'--ticks','1','--target','world-10000','--target','world-0')
python @base @edge
python @base @edge
$cursor = 0
do {
    $page = python @base inspect --limit 1024 --cursor $cursor | ConvertFrom-Json
    if (-not $page.success) { throw $page.error.message }
    foreach ($item in $page.result.items) {
        $expected = [int]($item.target -in @('world-0','world-10000'))
        if ($item.tick -ne $expected) { throw $item.target }
    }
    $cursor = $page.result.next_cursor
} while ($null -ne $cursor)
```
