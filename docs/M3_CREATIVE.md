# P09　從物件到成品

使用 Blender 4.5.18 的背景程序建模。場景以公尺為單位，Z 軸向上，物件名稱和永久 ID 都可用來指定既有物件。這些指令使用一般場景。城市世界的規則與協作工作階段仍由原有入口管理。

## 以 CLI 建立第一件作品

在專案目錄開啟 PowerShell，使用新的工作空間。每行 CLI 都是獨立程序，可隨時切換至其他用戶端接手。重跑時換用新的場景名稱。

```powershell
$ws = Join-Path $PWD 'vase-workspace'
.\b3d.cmd workspace init still --path $ws --json
.\b3d.cmd scene create --name Still --workspace $ws --json
$scene = @('--workspace', $ws, '--scene', 'Still', '--json')
.\b3d.cmd mesh cube --name Table --dimensions '[2,1.2,0.1]' --location '[0,0,0.75]' @scene
.\b3d.cmd mesh cylinder --name Vase --radius 0.14 --depth 0.34 --location '[0,0,1.5]' @scene
.\b3d.cmd select faces --name Table --direction up @scene
.\b3d.cmd spatial place --name Vase --on Table @scene
.\b3d.cmd material create --name Jade --color '#268384' --roughness 0.2 --object Vase @scene
.\b3d.cmd api get --name Vase @scene
.\b3d.cmd render image --angle perspective @scene
.\b3d.cmd export scene --format glb @scene
```

建立網格、改動材質等寫入會產生版本。傳入 `--base-revision` 可要求以先前版本為基準。查詢、取景、渲染與匯出不推進場景版本。回覆的 `result.artifacts.blend` 是原生檔，`result.results` 按步驟順序排列，渲染與匯出會包含主要檔案的 `path` 和完整 `files`。如需一次交付多個操作，可用 `scene run --file` 傳入下列格式的 JSON，避免逐步啟動 Blender。

```json
{
  "steps": [
    {"operation":"animation.timeline","parameters":{"start":1,"end":48,"fps":24}},
    {"operation":"animation.track","parameters":{"name":"Vase","frames":[
      {"frame":1,"location":[0,0,0.97]},
      {"frame":24,"location":[0.25,0,0.97]},
      {"frame":48,"location":[0,0,0.97]}
    ]}},
    {"operation":"composite.setup","parameters":{"exposure":0.3}},
    {"operation":"render.animation","parameters":{"width":640,"height":480,"samples":4,"angle":"perspective","format":"mp4"}}
  ]
}
```

單一請求的全部步驟在同一個 Blender 程序內執行，失敗時不發布部分場景。巢狀步驟如有 `targets`，只能在接受既有物件的操作指定一個物件，不能與 `parameters.name` 矛盾。場景目標由最外層指定。

## 可探索操作

| 操作 | 範圍與前提 |
|---|---|
| `mesh.cube`、`mesh.sphere`、`mesh.cylinder`、`mesh.data`、`mesh.bevel` | 基本幾何、自訂頂點與面、直接倒角。自訂資料的 faces 使用從零開始的頂點索引 |
| `select.faces` | 在世界或局部座標依面法線與角度容差選取，回傳求值後面編號及幾何資料。拓撲改變後應重新查詢 |
| `spatial.place`、`spatial.distance` | 從物件底部中心沿世界負 Z 尋找支撐面，保持水平位置。量測為垂直間距，不是任意方向的最短距離 |
| `material.create`、`material.assign`、`world.background` | Principled 材質、指定物件材質及環境照明。十六進位字串採 sRGB，數字陣列採線性 RGB |
| `camera.create`、`light.create` | 透視或正交攝影機，方向由目標點決定。支援 SUN、AREA、POINT、SPOT |
| `animation.timeline`、`animation.track` | 整數影格、位置、XYZ 歐拉角弧度及縮放。可指定 LINEAR、BEZIER、CONSTANT。replace_location 只替換位置軌 |
| `composite.setup`、`render.image`、`render.animation` | 曝光與柔光，Cycles CPU 取景，PNG、PNG 序列或無聲 H.264 MP4。MP4 需要偶數尺寸與不透明背景 |
| `export.scene` | 含動畫的 GLB 或目前影格的 OBJ。輸出到隔離的成品目錄，保留既有同名成果 |
| `api.coverage`、`api.describe`、`api.get`、`api.set`、`api.call` | 探測目前 Blender 建置、查詢識別、讀寫指定資料及執行明確開放的操作器 |

## 查詢實際原生能力

```powershell
.\b3d.cmd api coverage --kind operator --query object.shade --limit 10 --json
.\b3d.cmd api describe --identifier object.shade_smooth --json
.\b3d.cmd schema animation track --json
```

前兩個查詢可在未建立工作空間時執行。結果標示版本、建置、模式和上下文。以 `next_offset` 配合 `--offset` 續頁。`supported` 表示目前有明確開放的 CLI 路徑，`verified` 另要求該建置與模式具有驗收證據。物件可讀名稱、類型、可見性、位置、旋轉、縮放及尺寸，另可計算世界座標包圍盒。可寫欄位為 location、rotation_euler、scale、dimensions。api.call 只允許 object.shade_smooth、object.shade_flat，作用於當前場景可編輯且沒有共用網格的指定物件。

本次背景建置 4b433dc91dcc 掃描到 6,297 項操作器、RNA 型別及 Object 屬性。在[原生測試](../tests/test_creative_api.py)中，已對 9 個低階識別完成該建置及模式的驗收。其他項目保留探索資訊。GUI 操作器、任意 Python 腳本、任意屬性與完整節點圖編輯均未由此入口開放。

## M4　依引擎增加的道路操作

指定工作空間，先確認目前通道的建置。下方的 `$ws` 請設為已啟用自訂引擎的工作空間。

```powershell
.\b3d.cmd api coverage --workspace $ws --query b3d --json
```

`result.environment.road_capabilities` 列出該 Blender 程序實際提供的識別。查詢既有場景的鎖定版本時，把 `{"operation":"api.coverage","parameters":{"query":"b3d"}}` 作為 `scene run` 的唯讀步驟，讀取 `result.results[0]`。目前通道和既有場景可使用不同建置。自訂入口由 `paths` 提供對應的 CLI 操作，`verified` 不會僅因識別出現就變更。

以下是兩種獨立選項。各自在具備相應能力的工作空間建立場景。原版 Blender 缺少這些功能時，操作回傳 `CAPABILITY_UNAVAILABLE` 及所需原生識別，舊場景不變。

**原生擴充**　[DLL 道路操作器](M4_EXTENSION.md)的識別是 `mesh.b3d_road`，建立沿 Y 軸延伸的網格。寬度、長度和彎曲參數均以公尺表示，segments 為 1 至 65,536 的整數。回傳原生演算法的增益 `bend_gain` 及幾何量測結果。普通網格可用原版 Blender 重開編輯。

```powershell
.\b3d.cmd scene create --workspace $ws --name Street --json
.\b3d.cmd mesh road --workspace $ws --scene Street --name Ribbon --width 6 --length 10 --segments 4 --bend 2 --json
```

**核心節點**　`GeometryNodeB3DRoad` 建立中心位於原點的幾何節點道路。物件保留未套用的幾何節點修改器，使用相容的自訂 Blender 重開後可調整 Lanes、Lane Width、Length。以下三車道範例預期求值為 8 個頂點、3 個四邊形、252 平方公尺。步驟回傳的 `vertices`、`faces`、`area` 是修改器求值後的結果，原始輸入網格為空。

```powershell
.\b3d.cmd scene create --workspace $ws --name Avenue --json
.\b3d.cmd geometry road --workspace $ws --scene Avenue --name ThreeLanes --lanes 3 --lane-width 3.5 --length 24 --json
```

## 實機示範

執行 `python scripts/creative_demo.py` 可重建[青瓷與金桔的桌面靜物](../scripts/creative_demo.py)。首次輸出到 `demo/m3/creative`，已有目錄時另建子目錄。檢視 `report.json` 中的 A01、A03 及 `steps.json` 可確認完整操作。成品包含 `citrus.blend`、`citrus.glb`、`front.png`、`top.png`、`preview.png`。

A01 比對旗標與標準輸入建立物件後，兩個獨立場景的公尺尺寸與位置一致。A03 依語意選取桌面，驗證放置接觸的面在選取集合中，原生讀回花器底面與桌面間距為 0 公尺。桌子及無關果盤不變，正視與俯視影像來自同一場景版本。
