# M18 計畫、同步與復原

三個入口透過 [M18 編輯命令](../../b3d/game_commands_m18_sync.py) 及[來源解析](../../b3d/game_editor_sync.py) 呼叫 M8。編輯器只保存按摘要定址的基準、計畫與交易索引。提交、事件序號、三方差異和反向提案都使用 [M8 同步日誌](../../b3d/m8_sync.py)。

## 從固定來源移門

先在已初始化的工作空間匯入場景並編譯世界，或讓世界與未編譯的場景使用相同 ID。以下以已存在的 `harbor` 和門的永久識別碼 `door` 示範。

```powershell
$ws = 'E:\Projects\coast'
$scene = (.\b3d.cmd game editor scene harbor --workspace $ws --json | ConvertFrom-Json).result
$base = $scene.revision
$change = '[{"world_id":"harbor","resource_id":"door","field":"transform.local.translation_m","layer":"override","value":[1.5,0,0]}]'
$plan = (.\b3d.cmd game editor plan harbor --workspace $ws --base-revision $base --changes $change --json | ConvertFrom-Json).result
$plan.items | ConvertTo-Json -Depth 12
```

確認 `scope` 中的場景、父級、掛載位置、寫入方式與座標，並檢視 `invalidated` 和 `hot_update_candidates`。下列命令依次提交、撤銷、重做，每次都引用相應版本。

```powershell
$edit = (.\b3d.cmd game editor apply harbor --workspace $ws --base-revision $base --plan-id $plan.plan_id --json | ConvertFrom-Json).result
$undo = (.\b3d.cmd game editor undo harbor --workspace $ws --base-revision $edit.revision --edit-id $edit.edit_id --json | ConvertFrom-Json).result
.\b3d.cmd game editor redo harbor --workspace $ws --base-revision $undo.revision --edit-id $undo.edit_id --json
```

- 多世界使用同一組 `targets` 讀取 `game.editor.scene` 頂層的 `revision`。多個場景含有相同資源 ID 時須同時提供 `scene_id` 與 `mount_id`。單次掛載的識別碼等於場景 ID。來源已被其他世界引用時，場景提交會產生新來源版本，已編譯實例仍固定原清單。
- `transform.world.translation_m` 會反解掛載及祖先矩陣。父級同批移動時請使用局部座標。編輯層 `override` 依 M8 來源映射選擇實際可寫方式，生成物保留覆寫，原生資料另寫副本，基色使用實例材質。`components` 整包替換不開放，圖與音訊請使用其領域動作。
- 提交只接受 `plan_id`。發生 `REVISION_CONFLICT` 時讀取 `conflicts` 內的基準、目前、提案值，再以 `game.edit.resolve` 選取 `current`、`proposed` 或 `manual`。用 `game.edit.sync` 提交解決提案後，單場景可用返回的 `transaction_id` 作為 `undo` 的 `edit_id`。來源生成鍵、固定依賴、建置或掛載變動需重新規劃。
- 多場景採逐場景提交，`PARTIAL` 會列出成功交易與逐場景診斷。跨場景 `atomic=true` 會在提交前回 `CAPABILITY_UNAVAILABLE`。刪除、同值空提交不支援欄位逆轉。編譯及實例跟隨需另外執行。

## 可重現驗收

測試均建立新工作空間。GUI 腳本在新的 Windows 桌面執行，不切換使用者目前的桌面。GUI 與試玩腳本會印出獨立證據目錄，保留請求與回覆、操作軌跡、版本和差異。CLI 腳本可選填尚不存在的輸出檔名。

```powershell
python scripts/check_m18_sync.py
python scripts/check_m18_sync_gui.py
python scripts/check_m18_sync_play.py .runtime\m10\check\b3d-game.exe
```

| 案例 | 實測與限制 |
|---|---|
| M18-A03 | CLI 案例使用 38 筆請求，涵蓋父級競寫、雙城部分成功、多重掛載同名資源、建置失效、撤銷保留無關變更，以及父級平移 1 m 時世界 4 m 轉為局部 3 m。GUI 以 Blender 4.5.18 LTS（`4b433dc91dcc`）運算子、Tk 視窗和獨立 CLI 競寫。門的三值依次為 2、1.5、3 m。解決、撤銷再重做後，另一城的門仍在 2 m，燈光維持 80。燈光為匯出 glTF 後新增的 M8 欄位。兩個同世界 M10 無視窗實例在此期間持續使用同一份原編譯包。 |
| M18-A04 | [升降門回寫](M18_WRITEBACK.md) 的無視窗驗收涵蓋跟隨材質、固定版本、碰撞另開、失敗不換包。玩家開門後只提交 `tower_door.position`，角色位置另留提案，排除速度。獨立 CLI 和重新編譯的新實例均讀到提交值。 |
| M18-A05 | Tk 視口實際接收滑鼠事件，拖曳時只有預覽，放開形成單筆草稿。確認檢查點後強制終止該測試程序。Blender 更新同一扇門後，從新工作副本找回 3 m 草稿及原基準，遠端仍為 1.5 m，回 `requires_revalidation=true`。重送同一冪等鍵的重做請求取得相同回覆，日誌仍只有五項。游標超出目前事件數後重新拉取完整欄位，回 `resync=true`。此處模擬遺失回覆後重送與無效游標，不包含實際網路中斷。 |

原始碼可查閱 [CLI 驗收](../../scripts/check_m18_sync.py)、[三入口驗收](../../scripts/check_m18_sync_gui.py)、[Blender 測試驅動](../../scripts/m18_sync_probe.py)及[試玩版本驗收](../../scripts/check_m18_sync_play.py)。GUI 案例沒有原生宿主時會標示空的 `instances`，該輪不可計入雙實例驗收。
