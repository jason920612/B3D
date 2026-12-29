# M8　從 Blender 讀取並核對原生場景

透過 `game.asset.import` 選擇 `format=blend` 和 `path`。先用 `game.asset.inspect` 讀取該版本的 `metadata`、`source_map` 與 `dependencies`，再以 `game.edit.sync` 提案與提交。每次寫入先另存至隔離檔，再啟動第二個 Blender 重開，核對節點、網格、材質、貼圖與提案欄位。原件保持不變。另用 `game.asset.export` 匯出規範化的靜態結果時，請指定新的 `.blend` 檔。

## 匯入選項

| 參數 | 效果 |
|---|---|
| `scene`、`collection`、`view_layer`、`frame` | 多場景必須選定唯一名稱或場景 ID。預設取選定場景的根集合、第一檢視層和保存的影格。 |
| `build_id` 或 `blender` | 可指定工作空間登錄的建置或受信任的執行檔絕對路徑。兩者一起指定時須符合鎖定值。預設解析工作空間的穩定通道。 |
| `dependency_root` | 預設來源目錄。逐項檢查外部依賴的實際路徑與摘要，缺件、越界或無法打包時停止。匯入保留原件摘要，另以 `packed_sha256` 記錄完成打包的副本。 |
| `pairing` | 保留物件的 `b3d_id`。缺 ID 時先按 `object:名稱` 側錄。重匯無唯一對應會回報 `REVISION_CONFLICT` 的 `pending`。例如 `{"object:NewTower":"tower","object:Buoy":null}` 分別指定延續舊 ID 和建立新對應。 |
| `target_build_id` 或 `target_blender`、`allow_bake` | 在來源建置檢查場景，在目標建置的空場景核對所需節點。僅對 [M5 已驗證的獨立靜態道路](../M5_MIGRATION.md) 允許明示 `allow_bake=true`，用來源建置轉為網格，再交給目標建置重開。 |

## 寫入與限制

局部變換採右手 Z 向上、公尺、列優先矩陣。網格依求值結果三角化，按角點拆分法線和 UV，鏡射保留在變換上。來源記錄保留 `b3d_world_tool`、`b3d_source`、烘焙來源和修改器資訊。材質支援無節點顏色或 Principled BSDF 與直接連線的 PNG、JPEG。修改基色時對目標物件建立獨立材質，共用原材質的其他物件保持不變。受節點驅動的基色需另換材質。

場景編輯可更改父子關係、位置、矩陣、顯示、材質槽、基色、相機、燈光與元件。禁止直接修改連結或跨場景共用的物件。匯出靜態場景不保留任意節點、修改器、動畫與約束。需繼續編輯這些內容時，使用保留原生檔的同步流程。匯入背景程序停用自動腳本，依賴檢查在 Blender 開檔後執行，請只使用受信任的原生檔與建置。

## 重現 M08-A05 與原生交換檢查

在 Windows x64 的原始碼根目錄執行。若未找到官方版或節點版，[測試](../../tests/test_m8_blend.py) 會標示略過，可用環境變數提供其他已驗證的建置。每次執行重新建立測試檔。

```powershell
$env:B3D_TEST_BLENDER = '1'
$env:B3D_M8_ROAD_BLENDER = (Resolve-Path .\.runtime\m4\install\blender.exe).Path
$env:B3D_M8_OFFICIAL_BLENDER = (Resolve-Path .\.runtime\blender\blender.exe).Path
$env:B3D_M8_ROAD_REPORT = Join-Path $env:TEMP ("M08A05-" + [guid]::NewGuid() + ".json")
python -X utf8 -m unittest discover -s tests -p test_m8_blend.py -v
```

本機使用兩個 Blender 4.5.18 LTS 建置。測試建立長 10 m、兩車道各寬 3 m 的道路，並行檢查原生求值及官方版相容性。未授權時回報 `INCOMPATIBLE_ENGINE`，明示授權後以三角形獨立量測兩份面積皆為 60 m²。核對永久 ID、烘焙輸入、原件前後摘要，再從原生版本改位置、另存及重開。報告包含建置鎖、版本、輸入摘要、來源映射與量測結果。

| M08-A05 本次執行 | 值 |
|---|---|
| M4 原生建置 SHA-256 | `a8188c1dbcce27dc43c5d3897b6bc6fdf6dcd211a9572bf94a35c62e544bf940` |
| 官方建置 SHA-256 | `8959b9801e03f57181df777b851119c82259820bc765e43754bffb0468b4254f` |
| 原件執行前與執行後 SHA-256 | `3164ba1bd5a17d882e67a7d297474731e1a0ded3d48074176a20642b01752c12` |
| 烘焙副本 SHA-256 | `25bd9506be138ae1fb0d18c05cb0ea31647b755676048ca957f374968ca23932` |
| 來源與副本的物件 ID | `obj_2694be41efcd46fab3dac46d72996449` |
| 原生編輯副本重開 | 局部位置 `[4, 2, 0]`，保留 `GeometryNodeB3DRoad` 與 `NodeGroupOutput` |

另以父子物件共用一份網格及材質驗證位置、基色、元件與 UV。以外部 PNG 建立測試場景後，移走原貼圖，再重開打包版核對貼圖位元。這些檢查只涵蓋背景 Blender，互動視窗與遊戲畫面另驗。
