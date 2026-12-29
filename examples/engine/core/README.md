# Blender 4.5.18 原生節點 B3D Road

這組補丁在 Blender C++ 核心新增 `GeometryNodeB3DRoad`。節點直接呼叫 Blender 網格建立函式，每條車道產生一個四邊形。沿 Y 軸伸展，X 軸總寬為車道數乘以單車道寬，中心為局部原點。無需載入 Python 外掛或自訂 DLL。

| 順序 | 插槽 | 型別 | 預設 | 限制 |
|---|---|---|---|---|
| 0 | Lanes | 整數 | 2 | 1 至 32 |
| 1 | Lane Width | 距離 | 3.5 m | 介面最小值 0.01 m |
| 2 | Length | 距離 | 24 m | 介面最小值 0.01 m |
| 輸出 | Mesh | 幾何 | | 車道數超出範圍或距離非正值時輸出空幾何 |

## 套用方式

先用 `engine fork` 將未修改的 4.5.18 原始碼複製到獨立工作樹。每次 `engine source --apply` 使用前一步返回的 `source_digest` 當作 `--base`。確保編譯使用 Blender 本體的建置設定。請勿直接修改既有安裝。

| 路線 | 補丁順序 | 預期結果 |
|---|---|---|
| 正常建置 | [road.patch](road.patch) | 註冊 RNA 型別並編譯道路節點 |
| ENG-04 錯誤復原 | [broken.patch](broken.patch)、編譯、[fix.patch](fix.patch)、再編譯 | 首輪在節點計算處出現 `B3D_INTENTIONAL_COMPILE_ERROR`，第二輪移除該診斷並得到與正常路線相同的來源 |

只選一條路線。若使用 Git 在一次性工作樹手動驗證，使用 `git -c core.autocrlf=false apply` 保留原始換行。補丁僅改動兩處。

- `source/blender/nodes/geometry/nodes/node_geo_mesh_primitive_grid.cc` 在獨立命名空間宣告插槽、求值與註冊函式，沿用現有 CMake 編譯單元。原本 Grid 節點維持原狀。
- `source/blender/makesrna/intern/rna_nodetree.cc` 登錄新 RNA 型別，供 Blender 自身與 Python 查詢。只編譯單一物件檔並不能代替重新產生 RNA、連結及啟動驗收。

## 背景實機驗收

在專案根目錄的 PowerShell，將 `$exe` 指向**已完成連結及安裝**的候選執行檔。選用新輸出目錄。每個動作啟動新的 Blender 程序，重開時由腳本自行載入上一步的檔案。

```powershell
$exe = 'E:\path\to\candidate\blender.exe'
$probe = (Resolve-Path .\examples\engine\core\probe.py).Path
$out = Join-Path $env:TEMP ('b3d-road-' + [guid]::NewGuid().ToString('N'))
foreach ($action in 'discover','create','reopen') {
    & $exe --background --factory-startup --disable-autoexec --python-exit-code 1 --python $probe -- $action $out
    if ($LASTEXITCODE -ne 0) { throw "驗收失敗 $action" }
    Get-Content -LiteralPath (Join-Path $out "$action.json") -Raw
}
```

1. `discover.json` 的 `available` 應為 true。對官方基準單獨執行 discover 時預期為 false。
2. `create.json` 先驗證三條車道的 8 個頂點與 3 個面，總寬 10.5 m、長 24 m、面積 252 m²。改為四條車道後必須重新求值為 10 個頂點、4 個面、14 m 寬、336 m²。最後改回三條再儲存 `road.blend`。
3. `reopen.json` 在新程序中檢查型別、節點輸入及修飾器求值，再次調整車道數，驗證場景仍可編輯。腳本拒絕覆寫同名報告與成品。

若要讓未安裝節點的其他 Blender 版本使用結果，請保留原始工程，另在候選引擎將求值後的網格烘焙成副本。烘焙副本不再具備道路節點參數。
