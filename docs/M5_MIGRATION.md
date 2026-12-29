# M5 · 檢查及遷移工作空間

需要在不同電腦繼續編輯時，先用 [工作空間攜出與還原](M3_BUNDLE.md) 搬移版本資料。若兩邊使用相同的 Blender 建置，還原後可以直接工作。若要改用不同建置，先檢查目前每個場景，再另存遷移副本。整個過程保留原工作空間。

## 1. 確認來源和目標

在 PowerShell 執行以下命令。便攜版以 ZIP 解開後的目錄為起點。從原始碼執行時可把 `.\b3d.exe` 換成 `.\b3d.cmd`。範例的三個目錄各自獨立，目標目錄必須尚未建立。

```powershell
$ws = 'D:\Projects\restored'
$dest = 'D:\Projects\migrated'
.\b3d.exe engine list --workspace $ws --json
$check = .\b3d.exe workspace preflight --workspace $ws --engine official --json | ConvertFrom-Json
if (-not $check.success) { throw $check.error.message }
$check.result.items | Format-Table scene_id,source_version,compatible,can_bake,missing_nodes
$check.result.missing
```

預檢命令執行成功僅表示取得結果。請先讀 `compatible` 和每個場景的 `losses`。場景的來源鎖按建置 ID 解析，不會直接執行封裝裡列出的舊電腦路徑。若來源引擎不存在，在還原目錄以 `engine register --path` 登錄相同版本的本機執行檔。M4 的候選版本須指定完整建置目錄下的 `manifest.json`。建置 ID 必須完全符合，只有相同版本名稱不足以解除鎖定。僅登錄可信任的來源。

目標 `official` 指目前的基準引擎，可透過 `B3D_BLENDER` 指定。亦可傳入本機通道或精確建置 ID。選擇非基準建置前需在來源工作空間完成 `engine test` 檢查。若先前尚未取得驗收記錄，使用 [引擎版本管理](M5_ENGINES.md) 所述的登錄與驗證流程，再執行預檢。

## 2. 建立新副本

確認全部相容後執行以下命令。傳入預檢時的來源版本，避免將期間新增的修改納入先前的決定。目標可使用預檢結果中精確的建置 ID。

```powershell
if (-not $check.result.compatible) { throw '請先查看不相容原因' }
$rev = $check.result.revision
$build = $check.result.target.build_id
.\b3d.exe workspace migrate --workspace $ws --path $dest --engine $build --base-revision $rev --json
```

預檢只檢查各世界與一般場景的現行版本。遷移會先匯出完整版本快照，複製至暫存工作空間，再逐一重開驗證幾何、永久 ID、材質識別、相機、時間與單位。相容的原生檔直接複製，不重新編碼。每個現行場景在新目錄增加一個版本，原有版本、覆寫和原始建置鎖仍保留。已發布的靜態預覽或先前匯出的檔案屬於歷史版本，需要新版預覽時請重新取景。

驗證沒有通過、資料缺少、仍有協作衝突、目標目錄已存在或來源版本在遷移中改變時，命令停止，不會發布新目錄。另存需要暫存封裝和完整副本的空間。正在進行的任務及未提交的 GUI 修改不隨工作空間搬移。新的引擎登錄仍指向本機安裝，不會複製執行檔。

## 3. 明確選擇是否烘焙

若官方版不認得 M4 的 `GeometryNodeB3DRoad`，預檢會指出該節點及其損失。當整體 `can_bake` 為 true，且你接受失去車道數、寬度和長度的節點編輯能力時，才執行下列命令。

```powershell
if (-not $check.result.can_bake) { throw '此工作空間不適用烘焙' }
.\b3d.exe workspace migrate --workspace $ws --path $dest --engine $check.result.target.build_id --base-revision $check.result.revision --allow-bake --json
```

支援的轉換限獨立、靜態的道路節點修改器。來源引擎實際求值得到普通網格，官方版再重開比對。物件的 `b3d_bake_provenance` 保存原節點輸入。一般場景可用 `scene inspect` 的 `source.provenance.migration` 查詢來源版本、檔案摘要及兩個建置 ID。未知節點、缺少渲染器和未封裝的外部檔案不會因加入 `--allow-bake` 而被略過。此處比對現行影格及場景結構，並未保證所有材質外觀或每個影格跨引擎完全一致。

## 4. 回到原件

重新指定 `--workspace $ws` 即可回到原工作空間。回覆中的 `rollback.workspace` 與 `rollback.revision` 也記錄原目錄和遷移前的版本。查閱新目錄內的一般場景歷史可指定 `scene inspect --scene 場景名稱 --revision 原場景版本`。回退引擎通道不會恢復已烘焙的節點。若要繼續編輯原節點，仍須以原建置開啟原件。

## 驗收

開發目錄使用 `python scripts/migration_demo.py` 可在新的示範目錄重跑遷移。需要已有的 M4 核心報告及其完整候選建置，城市測試另需 Blender 4.5.17。使用 `--road-only` 可單獨驗證 ENG-06。本機試驗已確認道路烘焙前後均為 3 個面及 252 平方公尺。另一份 4.5.18 到 4.5.17 的城市副本保留原有 12 棟建築與藍色外牆覆寫。同一台電腦的隔離目錄驗證不等於第二台電腦測試。
