# M4 · 引擎原始碼與獨立修訂

每個引擎來源分支都在本機工作空間的 `.b3d/forge/sources` 內保存自己的修訂。查詢、修改、比較與匯出都能由不同 CLI 程序接手。同一份來源可以建立多個分支，編譯中的版本仍可依原摘要找回。

## 建立 Blender 本體的修訂

以下 PowerShell 命令在專案根目錄執行，使用新工作空間。完整來源預設為 `.runtime/m4/src`。可在目前終端設定 `B3D_BLENDER_SOURCE` 指向其他已解壓的 Blender 來源，或在建立分支時使用 `--path`。

```powershell
$ws = '.\my-engine'
.\b3d.cmd workspace init engine --path $ws --json
$base = (.\b3d.cmd engine source --engine official --workspace $ws --json | ConvertFrom-Json).result
$branch = (.\b3d.cmd engine fork --from $base.build_id --name road-dev --workspace $ws --json | ConvertFrom-Json).result
$file = 'source/blender/nodes/geometry/nodes/node_geo_mesh_primitive_grid.cc'
.\b3d.cmd engine source --engine road-dev --read $file --workspace $ws --json
$edited = (.\b3d.cmd engine source --engine road-dev --apply examples/engine/core/road.patch --base $branch.source_digest --workspace $ws --json | ConvertFrom-Json).result
.\b3d.cmd engine source --engine road-dev --diff --workspace $ws --json
.\b3d.cmd engine source --engine road-dev --read $file --base $branch.source_digest --workspace $ws --json
.\b3d.cmd engine source --engine road-dev --export .\road-dev-copy --base $edited.source_digest --workspace $ws --json
```

上述範例只準備修訂，不會觸發編譯或切換通道。使用 `--from official` 可直接從官方來源分支，也可以傳入現有來源分支名稱，或本工作空間仍保有來源快照的候選建置 ID。

## 建立局部原始碼分支

若目標為專用擴充，可直接以小型來源樹啟動。以下指令只複製 C++ 演算法與 Blender 橋接來源。後續編譯應指定 `--profile extension`。

```powershell
.\b3d.cmd engine fork --from official --name ext-dev --path examples/engine/extension --workspace $ws --json
.\b3d.cmd engine source --engine ext-dev --read road.cpp --workspace $ws --json
```

## 來源、摘要及寫入邊界

- `build_id` 和 `binary_id` 記錄參考執行檔，`source_digest` 由相對路徑和檔案內容摘要決定。以 `--base` 讀取舊修訂時，CLI 核對實際檔案內容。完整原始碼包含約一萬四千個檔案，核對需要時間。
- `source_match` 是基準相符程度。已核對的 Blender 4.5.18 官方來源及 Windows x64 可攜執行檔皆相符時為 `official_release`，只有來源相符為 `source_only`，自訂或無對照資料為 `unverified`，套用補丁為 `modified`。來源和官方二進位同屬一個發行版，不保證本機建置逐位元相同。
- 取源忽略 Git 中繼資料、B3D 工作空間及外部平台預編譯庫。編譯時需另備相依庫。普通檔案以外的連結、重新解析點不接受。來源讀取及補丁限制每檔 8 MiB。差異提供 `changed` 路徑及 UTF-8 文字預覽，二進位和大型檔請使用匯出。
- 修改時必須指定目前的摘要。標準 Git unified diff 以 `a/`、`b/` 為根，使用本機 Git 對新副本套用。成功後才在短交易內確認分支仍是原版本，再更新指標。另一個操作者搶先提交會得到 `REVISION_CONFLICT`，請重新讀取與檢視差異。
- 原始安裝、先前修訂及其他分支均不會由補丁改寫。請勿直接編輯回傳的 `path`，需要外部工具時先匯出至新的空白位置。每個修訂保存完整副本，請預留對應的磁碟容量。建置須使用信任的來源與工具鏈，工作樹隔離不提供作業系統級程序沙箱。

驗收方式為 `python -m unittest tests.test_forge_source -v`。涵蓋版本讀回、補丁失敗、受保護路徑、並行提交、建置對應、快照遭外部更改及匯出保護。
