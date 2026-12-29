# M11　從 Blender 副本烘焙材質通道

`game.material.bake` 從 Blender 的 Principled BSDF 插槽取得指定影格的值，在暫存副本中烘焙並編譯一份不可變的 M11 材質候選。這項操作不更新 M8 來源、不替換既有實例、不寫外部影像。它和 [M11 的靜態間接照明](M11_START.md) 分開計算。

## 選擇來源和插槽

先用已初始化的工作空間。每筆來源都要明選場景、M8 實體識別、材質槽、UV、影格、輸出材質 ID 和通道。以下使用 M8 已固定的 `.blend` 版本及其建置鎖。原生宿主須含 lighting 模組。

```powershell
$ws = Resolve-Path .\studio
$version = .\b3d.cmd game asset inspect coast --workspace $ws --json | ConvertFrom-Json
$selection = @{
    asset_id = 'coast'
    revision = $version.result.items[0].revision
    scene = 'Scene'
    entity_id = 'object:Rail'
    slot = 0
    uv = 'UVMap'
    frame = 12
    material_id = 'rail'
    channels = @('base_color','roughness','metallic')
}
$sources = ConvertTo-Json -InputObject @($selection) -Depth 5 -Compress
$baked = .\b3d.cmd game material bake --sources $sources --width 128 --height 128 --profiles '["G1"]' --allow-bake true --workspace $ws --json | ConvertFrom-Json
$baked.result.bakes
$lighting = @{candidate=$baked.result.candidate; bindings=@{tower='rail'}} | ConvertTo-Json -Depth 4 -Compress
```

將 `$lighting` 傳給 `game render capture --shading lit --lighting $lighting`，對應的物件鍵來自該視圖清單的 `mapping[].draw_key`。要回復舊版，改傳先前的候選摘要即可。材質候選不需要 Blender 常駐。

M8 以直接影像貼圖為主要交換格式。若來源尚無法匯入，例如程序雜訊驅動粗糙度，以上 `$selection` 中的 `asset_id` 和 `revision` 可改成以下兩欄，再重新建立 `$sources`。

```powershell
$selection.Remove('asset_id')
$selection.Remove('revision')
$selection.path = (Resolve-Path .\coast.blend).Path
$selection.source_digest = (Get-FileHash -Algorithm SHA256 -LiteralPath $selection.path).Hash.ToLowerInvariant()
```

相對路徑以工作空間為基準。外部貼圖預設限來源所在目錄，必要時在該筆來源指定 `dependency_root`。可另以 `--blender` 傳入執行檔絕對路徑，或 `--build-id` 指定建置鎖。M8 版本不可另改依賴目錄。多筆來源共用一份候選，任一失敗都不發布。長任務可加 `--async`，用 `task get` 與 `task cancel` 管理。

## 通道與界線

| 通道 | 取值方式 |
|---|---|
| `base_color` | 直接取 Base Color，場景線性 RGB，要求各分量在 [0,1]。 |
| `roughness`、`metallic`、`opacity` | 分別取 Roughness、Metallic、Alpha，純量資料在 [0,1]。指定 opacity 時需同時指定 `coverage=blend` 或 `mask`，遮罩預設 `cutoff=0.5`。 |
| `normal` | Blender 切線空間法線，+Y，資料貼圖接 M11 的 `tangent_normal`。不接受鏡射變換。 |
| `emission` | Emission Color 乘 Emission Strength，再乘明示的 `emission_cd_m2_per_unit`。這是操作者提供的映射假設，不能當作由瓦數推得的光度。 |

只輸出選定的通道，其餘使用 [M11 材質預設值](M11_MATERIAL.md)。例如只選粗糙度時，來源基色不會一起轉入。顏色及純量接獨立發光節點求值，排除光源、環境、陰影和顯示轉換。影像以 v=0 為首列，使用 clamp。每組所有通道的 texel 合計上限為 524,288。

- 只接受指定材質槽覆蓋整個網格、同一份作用中與渲染 UV、單張 [0,1] 圖塊，不接受退化或重疊的 UV。M11 的 UV0 對應來源的這份 UV。
- 要求單一 Principled BSDF 直接連到 Cycles 表面。拒絕位移、未固定的外部程式庫、驅動程式、未知節點群組與腳本。沿選定插槽逐條追蹤上游，遇到 Fresnel、Layer Weight、Light Path、Camera Data、反射或相機座標等視角相依輸入時回覆 `MATERIAL_UNSUPPORTED`，附節點、插槽與其他可選通道。不能把視角相依結果烘成通用貼圖。
- 只固定指定影格，動畫或拓撲變動需以新影格或新來源版本重新烘焙。相依檔或來源摘要不符時拒絕發布。回覆的 `bakes` 記錄影格、物件、UV、插槽、建置、外部依賴、來源節點、未輸出連線和各通道摘要。原生編譯回傳 `materials[].preview` 與 `source_map`，可直接核對中心 UV 取樣。

## Windows 獨立編輯器

編輯器帶有 Python 與原生宿主。Blender 需另備 4.5 或以上版本，並在材質面板的 `game.material.bake` 操作填入 `blender` 執行檔絕對路徑，或使用工作空間既有的引擎鎖。從解壓根目錄可執行以下探索指令。

```powershell
.\b3d-editor.exe schema game.material.bake --panel material --json
.\python\python.exe -B -m b3d help game material bake --json
```

以編輯器所附 CLI 執行上述工作空間範例時，將 `b3d.cmd` 換成 `.\python\python.exe -B -m b3d`。指定不存在的 Blender 執行檔會回覆 `MISSING_DEPENDENCY`，不會改用別的版本。

開發者可從專案根目錄驗收真正的 Windows ZIP。腳本先核對檔案摘要，解壓到新目錄，限制 PATH 並由內附的編輯器用戶端經 CLI 完成 M8 匯入、原始檔及固定版本烘焙、場景擷取和像素檢查。它不會開啟 GUI 或改寫 ZIP。

```powershell
python scripts/m20_bake_windows.py --archive <編輯器ZIP> --blender <Blender執行檔> --report <新JSON檔>
```

舊 Harbor 編輯器 ZIP 不含此操作。Beacon 原封編輯器已收錄烘焙模組。報告中的 `overlay=true` 僅代表開發副本相容性，不列入正式驗收。

## Linux 獨立編輯器

Ubuntu 使用系統 `/usr/bin/python3` 和 Linux 版 Blender，不使用 Windows 的執行檔。驗收腳本只接受原封 tar.gz，先核對清單及檔案摘要，再從解壓目錄呼叫材質面板動作。需使用含 M11 烘焙操作與 CPU lit 宿主的編輯器版本。

```bash
python3 -B scripts/m20_bake_linux.py --archive b3d-editor-linux-x64.tar.gz \
  --blender "$HOME/.cache/b3d-m11/blender-4.5.18-linux-x64/blender" --report bake-linux.json
```

Ubuntu WSL 已核對[官方 Blender 4.5.18 校驗碼](https://download.blender.org/release/Blender4.5/blender-4.5.18.sha256)，使用私有快取中的 Linux x64 可攜版和 Cycles CPU 執行烘焙。

## Beacon 原封編輯器結果

兩份封裝皆先逐檔驗證摘要，再從解壓目錄執行材質面板操作。報告存於 `.runtime/m20/beacon/`，均記錄 `overlay=false`、`missing_before_overlay=[]`、`source_unchanged=true`。

| 平台 | 執行環境 | 封裝 SHA-256 | 報告 |
|---|---|---|---|
| Windows x64 | 隨附 Python、外接 Blender 4.5.18 LTS | `64e5001ab2209d0702014c479f4c4c7b1d77613ec276e59ae249df8b66d52e2b` | `bake-win.json` |
| Linux x64 | Ubuntu WSL、系統 Python、外接 Blender 4.5.18 LTS | `16610b871e51d0646be6ca4fb3e40e740f6808181512b4af94bcbfb631b1dbce` | `bake-linux.json` |

兩平台都通過原始 .blend 與 M8 固定版本的基色、粗糙度烘焙。各自兩種來源的中心取樣一致，兩平台的操作規格摘要、八個必要 Python 檔案摘要及 8 × 8 擷取圖 [4,4] 的圖層讀值亦相同。讀回基色 [0.180000007,0.5,0.75]、粗糙度 0.349999994。缺少指定 Blender 時均回覆 `MISSING_DEPENDENCY`。兩邊各自建立來源檔，候選摘要含來源與建置識別，因此不要求跨平台候選摘要一致。驗收透過編輯器用戶端執行，未測 GUI 點擊。

## 驗收

```powershell
python -m unittest tests.test_m11_bake.BakeContract
$env:B3D_TEST_BLENDER = '1'
$env:B3D_M11_BINARY = '.runtime/game/build/b3d-game.exe'
$env:B3D_M8_OFFICIAL_BLENDER = '.runtime/blender/blender.exe'
python -m unittest tests.test_m11_bake.BakeIntegration
```

若需保存原始讀值，在整合測試前設定 `$env:B3D_M11_REPORT` 指向尚不存在的 JSON 檔，父目錄須存在。測試不覆寫已有檔案。

Windows x64、Blender 4.5.18 LTS 與原生 M11 實測通過六個契約測試及一個整合測試。契約檢查 CLI、通道型別、上游視角、UV、來源衝突及取消，整合測試在暫存工作空間執行 CLI、Blender、M8 和原生材質編譯。

| 操作 | 觀察 |
|---|---|
| 8 × 8 程序灰卡，影格 1 | 低 v 列取樣為 0.180000007，高 v 列為 0.5。改燈至 5000 W、檢視曝光至 +4 EV 後，六個通道的浮點貼圖逐值相同。 |
| 將候選綁定至 ray8 平面 | `game.render.inspect` 在 [4,4] 讀回粗糙度 0.35、金屬度 0.3、透明度欄位 0.6、發光 [2,4,6]。平面法線 z 約 1。 |
| M8 匯入直連 PNG 後指定 revision | 取回固定版本與來源影像節點，所有來源 .blend 和外部 PNG 摘要均未變。 |
| Fresnel 驅動基色、縮小依賴根目錄 | 分別收到 `MATERIAL_UNSUPPORTED`、`MISSING_DEPENDENCY`，未用替代色發布。 |

Blender 4.5.18 把預設材質的內建筆刷來源列入檔案路徑。讀取原始檔時，只有本機內建筆刷檔路徑與材質弱引用數目完全吻合且沒有連結程式庫時，才略過這項來源註記。外部貼圖仍受依賴根目錄和摘要約束。同版 Cycles 的平面法線編碼 z 實測為 1.000010014，因此只有法線允許 0.00002 的編碼邊界誤差，修正後再轉入 M11，其他純量和顏色不套用這項容差。
