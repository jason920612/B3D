# 配電盤維修圖

原生程式使用 [C++ 實作](../../game/play/graph/graph.cpp) 內的 `island.repair` 作為初版。啟用 `play` 模組會同時建置圖與 Lua。獨立遊戲不需要 Python。只有可選的[圖形編輯器](../../scripts/m10_graph_editor.py)需要 Python 及 Tk。

## 讀取與修改

在已建置遊戲的原始碼根目錄執行。選用新建的資料目錄即可保留既有專案。原生入口每次讀取一行 UTF-8 JSON。

```powershell
$game = '.runtime/game/build/b3d-game.exe'
$root = Join-Path $env:TEMP ('b3d-panel-' + [guid]::NewGuid())
$q = @{protocol='1.0';request_id='read-1';operation='game.graph.read';targets=@('island.repair');parameters=@{preview=@{has_fuse=$true}}}
$q | ConvertTo-Json -Compress -Depth 30 | & $game --root $root | Set-Content -Encoding utf8 panel.json
python scripts/m10_graph_editor.py panel.json --workspace island
```

從節點右邊的輸出埠拖至左邊的輸入埠即可連線。點擊標題後拖曳可移動，選取節點後可改屬性。選取 `repair`，將 `duration_ticks` 改成 150，保留 `ability_id`。將規劃存為 `graph-plan.json`。編輯器只匯出請求，尚未修改原版。

```powershell
$draft = Get-Content -Raw graph-plan.json | ConvertFrom-Json
$plan = $draft | ConvertTo-Json -Compress -Depth 80 | & $game --root $root | ConvertFrom-Json
if (!$plan.success) { throw ($plan.error | ConvertTo-Json -Depth 10) }
$apply = @{protocol='1.0';request_id='apply-1';operation='game.graph.apply';targets=$q.targets;parameters=@{plan_id=$plan.result.items[0].plan_id}}
$apply | ConvertTo-Json -Compress -Depth 30 | & $game --root $root
$q.request_id = 'read-2'
$q | ConvertTo-Json -Compress -Depth 30 | & $game --root $root
```

回讀 `result.items[0].preview.duration_ticks` 應為 150。從同一資料目錄啟動 `game.play.start` 才會讀取發布後的版本。直接開啟獨立玩家使用隨附的維修圖。舊試玩仍持有舊版。使用 B3D CLI 時工作空間與分支會決定對應的原生目錄，同一輪操作請沿用相同入口。

## 資產與執行限制

- `read` 支援 `revision`，初版為 `builtin`。新圖以新 ID 為目標、`base_revision=new`，由維修圖範本開始。回復時可讀舊版，再以目前版本規劃 `import`。過期請求保留兩份候選。
- `plan` 的 `changes` 按順序套用。節點用 `add/node`、`remove/node_id`、`set/node_id/parameters`、`move/node_id/position`。邊用 `connect/edge`、`disconnect/edge_id`、`reconnect/edge_id/from/to`。整體使用 `comments/value` 和 `import/source`。埠與效果由 `read.types`、`port_contract` 公開。版面與註解只影響 `layout_digest`。無法執行的未知節點會連同候選原文回報。
- `preview` 可傳 `interact`、`has_fuse`、`tick`、`seed` 和前次傳回的 `pending` 試算。延遲埠跨步儲存脈衝，其他環路拒絕。實際配電盤在互動當步提出維修請求，耗時與中斷由任務系統保存。延遲佇列目前僅供試算，其他自訂圖尚未自動訂閱世界事件。
- [腳本宿主](../../game/play/graph/script.cpp) 使用 [Lua 5.4.8 原始碼](https://www.lua.org/ftp/) 中的 VM 核心，來源封包 SHA-256 為 `4f18ddae154e793e46eeab727c59ef1c0c0c2b744e7b94219710d76f530629ae`。發行時隨附 [MIT 授權](../../game/play/graph/lua/LICENSE.MIT)。每次建立獨立 VM，僅允許已編入的文字腳本，未提供不受信程式的程序隔離，因此外來腳本一律拒絕。宿主只提供保險絲狀態、具名種子取樣和維修提案，不保存 VM。單次預算為 64 KiB、每 10 指令檢查的 10,000 指令、32 次宿主呼叫與 4 筆事件。超額不發布變更。這些上限是保護設定。
- 原生節點只支援 M6 鎖版的 `counter.v1`、`counter.v2`，要求節點明列 `permission=counter.write`。沿用 M6 模組 ABI 與 DLL 摘要檢查。尚未擴充任意第三方節點登錄、遷移或程序失敗後的自動重啟。

## 驗收範圍

[M10-A04 圖形與 CLI 往返驗收](M10_GRAPH_ROUNDTRIP.md) 另用兩次獨立 Tk 程序、整合宿主及播放器驗證拖線、拒絕錯誤候選和新舊版通關。

啟用 `BUILD_TESTING` 後建置 `test_m10_graph`，執行 `ctest --test-dir .runtime/game/build -R "^test_m10_graph$" -V`。測試涵蓋版本衝突、舊版讀取、語義與布局摘要、循環、超額、未授權腳本及 1,000 次 Lua 條件判定計時。測試不含使用者實際拖線、完整遊戲回放或乾淨機器驗證。

已用獨立 MSVC x64 建置連結 M6 核心與圖模組執行上述測試來源。修改持續時間為 150 後的語義摘要為 `e77bf246c376f5dc319e73ff65104e6dd5e333fd86156eade2b992a48acb018b`。本機並行建置期間，1,000 次建立 VM、判定及關閉共耗 231,034 µs。只測了維修互動的腳本成本，不能據此推算整場遊戲幀率。
