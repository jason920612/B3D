# M19 獨立研究來源套件

使用同版 M20 編輯器、發行索引與另附的研究來源 ZIP，可在本機建立新的開發目錄。建立過程只讀封存、核對內容和寫檔。無需 Git、GitHub、專案工作樹或正在執行的 Blender。玩家、編輯器、專服及 [SDK](M20_SDK.md) 原封不變。SDK 支援原生模組介面，這裡的套件用於編譯研究基準與候選。

## 多人連線研究

支援即時串流的新版快照會完整附上 `game/network` 模組。可用 `game.research.source` 指定 `modules=["assets","network","physics","play","trial"]` 與 `paths=["game/network/live.cpp","game/network/live.hpp"]` 檢閱推送與預測實作。Headland 的網路檔案僅供讀取及建置。後續[開發版修改範圍](M19_SOURCE.md)另含網路推送和模擬模組中的四個檔案。舊快照仍維持原有來源集合，組裝時不會從其他版本補入檔案。

Causeway 的網路模組使用 `game/network/player_link.hpp`。此標頭僅供讀取及建置，無法由研究補丁修改。封裝及組裝都從摘要已核對的網路來源判斷是否引用標頭，不必執行編輯器。若來源引用標頭而套件缺檔，回報 `MISSING_NETWORK_INPUTS`。若把標頭混入未引用它的舊版網路套件，回報 `NETWORK_VERSION_MISMATCH`。

## 十組原生模組研究

支援模組影響分析的開發版編輯器及同版來源快照會額外納入世界、NPC、動畫、光照、進階畫面與效果六組建置輸入，加上 Linux CPU 光照讀取場景與材質需要的九個唯讀 `game/render/` 檔案。Linux 建置此模組時需有 `pkg-config` 與 `gdk-pixbuf-2.0` 開發套件。連同既有資產、物理、玩法、網路共十組。來源 ZIP 中的建置輸入仍受[補丁範圍與驗證要求](M19_SOURCE.md)限制。Windows 的 NPC 研究只在新建的隔離輸出目錄關閉 CTest，不需附帶七個 M14 測試檔。預設研究宿主原有的記憶體探測與驗收維持原樣。

目前開發版共 297 個來源檔，其中 289 個供十模組研究使用。六組新增輸入包含 NPC 島嶼與登陸程式，另要求物理旋轉標頭 `game/physics/rotation.hpp`。缺件時封裝及組裝均會拒絕。新增的 [玩家入口](M20_PLAYER_ENTRY.md)標頭 `game/play/entry.hpp` 以唯讀方式收錄，不參與專服權威模擬的版本計算。舊版編輯器不能混用擴充套件。使用原發行索引與快照重封時，Headland 維持 193 檔，Seawall、Harborlight、Foundry 各維持 175 檔。

### Linux 十模組整合驗收

在專案原始碼目錄執行 `python3 -B scripts/check_m19_module_host.py` 可只核對研究來源集合及摘要。若要重建，先審閱來源與建置工具，再以 `--trusted-digest <已核准的 source_digest> --output <新目錄>` 執行同一指令。這一步會建置並執行本機程式，預設最多兩個平行編譯工作。輸出 `report.json` 記錄來源、工具鏈、三個執行檔的摘要及宿主實測結果。

[Linux x86-64 實測](M19_MODULE_HOST.json)以 `9ac4a4a` 的 295 份研究來源為輸入，從中取出 287 份在新目錄建置十模組宿主、伺服器與客戶端。再以 `0044e58` 的唯一來源差異 `game/world/stream.cpp` 增量重建。重新設定 CMake 後，串流單元和依賴網路指紋的 `game/network/module.cpp` 都有重編，三個執行檔摘要均改變。兩版宿主都回報相同的自由旋轉積分方法，島嶼步行在第 3,945 tick 完成，串流依序啟用 `0,0` 和 `1,0`。本項只驗證建置與所列宿主行為，不涵蓋多人連線或效能驗收。

[後續整合實測](M19_MODULE_HOST_89a9436.json)在 `89a9436` 更新 11 份來源後重建三個執行檔。原有旋轉、島嶼步行和串流探測結果一致，另核對 `block.ldlt.1` 每島 128 列的上限，並通過雙世界混音、循環、存檔與拒絕後回復測試。此版仍為 295 份來源，尚未加入玩家多世界入口。測試未使用實體音訊裝置。

## 收到套件後

`capabilities` 的 `native_modules` 列出此工具認得的十組原生模組。`modules` 保留既有特殊宿主和預設組合，其中 `trial` 是研究測試模組。`optional_modules` 說明網路及另外六組來源的選取條件。`expanded` 六組必須一併提供，且需要網路與支援模組影響分析的同版編輯器。

若要判斷手中這份 ZIP 實際包含哪些模組，請在核對工具後一併傳入來源包及受信任摘要。讀取 `bundle.native_modules` 與 `bundle.player_link_header` 即可區分舊版與 Causeway。這一步只核對來源包及內容，不寫檔、不執行套件內程式。編輯器與索引仍由 `assemble` 核對。

準備受信任的 Python 3.11 以上版本，將同次發行的 `index.json` 和自己平台的原封編輯器放在 `packages/`，另將 `source.zip`、`m19_authoring.py` 及選用的 `check_m19_authoring.py` 放在 `authoring/`。請在自己可寫、其他人無法改動的本機短路徑中工作。Linux 使用支援可執行權限的原生檔案系統。

先從可信的交付紀錄取得工具、索引與來源包各自的 SHA-256。單靠與檔案一同取得的自述摘要無法建立信任。下例的環境變數由操作者設定。核對工具後才執行，工具會分別核對索引、來源包及索引所指編輯器。檔案不符請停止並取得同版套件。

```powershell
$tool = 'authoring/m19_authoring.py'
if ((Get-FileHash $tool).Hash -ne $env:AUTHORING_TOOL_SHA256) { throw 'tool mismatch' }
$inputs = @('--index', 'packages/index.json', '--index-sha256', $env:INDEX_SHA256,
            '--bundle', 'authoring/source.zip', '--bundle-sha256', $env:SOURCE_ZIP_SHA256)
python -I -B $tool capabilities
python -I -B $tool capabilities --bundle authoring/source.zip --bundle-sha256 $env:SOURCE_ZIP_SHA256
python -I -B $tool assemble @inputs --platform windows-x64 --destination app
if ($LASTEXITCODE) { throw 'assembly failed' }
Push-Location app
try {
    .\python\python.exe -B -s -E -X utf8 -m b3d workspace init lab --path ../ws --json
} finally {
    Pop-Location
}
```

```bash
set -eu
printf '%s  %s\n' "$AUTHORING_TOOL_SHA256" authoring/m19_authoring.py | sha256sum -c -
python3 -I -B authoring/m19_authoring.py assemble --platform linux-x64 --destination app \
    --index packages/index.json --index-sha256 "$INDEX_SHA256" \
    --bundle authoring/source.zip --bundle-sha256 "$SOURCE_ZIP_SHA256"
(cd app && python3 -B -s -E -X utf8 -m b3d workspace init lab --path ../ws --json)
```

組裝目錄必須全新，父目錄必須存在。已存在的檔案或目錄會被拒絕。組裝中斷後另選新路徑重試，保留失敗目錄供檢查。套件只含研究建置所需的原生來源、編譯入口、測試和 Lua、nlohmann/json 的 MIT 授權。禁止額外寫入 `game/editor/`、Python 模組、執行檔及產品示範資料。若要移轉研究結果，請保留工作空間與其引用的建置路徑。

## 使用 CLI 修改及編譯

在 `app` 內，Windows 使用隨附的 `python\python.exe`，Linux 使用系統 `python3`。以 `-B -s -E -X utf8 -m b3d execute --stdin --json` 逐次送入請求，將工作空間換成絕對路徑。範例讀取記憶體核心。

```json
{
  "protocol": "1.0",
  "request_id": "read-memory-01",
  "workspace": "/absolute/path/to/ws",
  "branch": "main",
  "operation": "game.research.source",
  "targets": ["baseline"],
  "parameters": {"modules": ["memory"], "paths": ["game/src/memory.cpp"]}
}
```

接著用 `-B -s -E -X utf8 -m b3d schema game research patch --json` 查詢這版 CLI 的參數和範例。將最後的 `patch` 依序換為 `plan`、`build`、`inspect` 可查後續操作。支援記憶體測試、碰撞實驗、核心及 `assets,physics,play,trial` 無視窗宿主。套件未含渲染器、圖形編輯器的原生工程或 Blender 原始碼。可修改範圍由已封裝 CLI 決定，讀取結果的 `editable` 表示可修改性。

| 操作 | 目標 | 交給下一步的資料 |
| --- | --- | --- |
| `game.research.source` | `baseline` | `source_digest`、檔案摘要與內容 |
| `game.research.patch` | `baseline` | `patch_id`、差異及 `candidate_source_digest` |
| `game.research.plan` | `baseline` | `research_plan_id`、完整輸入清單和風險 |
| `game.research.build` | `research_plan_id` 的值 | 候選 `build_id`、原生產物與相依摘要 |
| `game.research.inspect` | 候選 `build_id` 或 `baseline` | `manifest`、`missing`、`history` |

原生編譯會執行本機工具及建置邏輯，沒有不受信任程式碼的隔離沙箱。先審閱來源、建置入口、補丁差異及計畫的 `read_set`。只對該次明確批准的子程序設定 `B3D_RESEARCH_TRUSTED_DIGEST` 為該候選的 `candidate_source_digest`。沒有授權時回報 `CAPABILITY_UNAVAILABLE`。基準和候選輸出在 `app/.runtime/m19/builds/`，可用各自的建置 ID 跨程序查驗。每組模組建議使用不同工作空間，避免套用已固定模組集合的基準。

| 平台 | 研究建置前提 |
| --- | --- |
| Windows x64 | PowerShell、Visual Studio 2022 C++ x64 工具與 Windows SDK。完整宿主另需 CMake、Ninja |
| Linux x86-64 | glibc、支援 C++23 的 Clang++ 和 ld。完整宿主另需 CMake 3.25 以上、Ninja、ar、ranlib 和 OpenSSL 3 開發套件 |

## 可重現的兩階段檢查

下列測試工具使用新目錄重做組裝，每次 CLI 呼叫均啟動獨立程序。預設以記憶體核心為例，在讀取統計時依現有配置數量預留清單容量。先確認腳本摘要，第一階段檢查未授權編譯被拒。檢視產生的 `cli.jsonl`、`report.json` 和來源後，只有在接受該補丁及其全部相依項目時，才執行第二階段。兩階段要用相同的輸入與模組。

```powershell
$check = 'authoring/check_m19_authoring.py'
if ((Get-FileHash $check).Hash -ne $env:AUTHORING_CHECK_SHA256) { throw 'check mismatch' }
python -I -B $check @inputs --work review
```

```powershell
python -I -B $check @inputs --work verified --approve-candidate $env:APPROVED_CANDIDATE_SHA256
```

Linux 將 `python` 換為 `python3`，以組裝範例中的四個索引與來源參數取代 `@inputs`。若要檢查完整宿主，兩次都加入 `--host`，另選新目錄和重新審閱該次摘要。檢查工具會重算來源與補丁摘要，核對兩份原生產物、來源未變及跨程序查驗結果。`compiled=true` 只證明建置和查驗通過。效能、物理一致性和發布適格性仍需另行驗證。

## 由發行端製作

使用 [同次凍結的來源與兩平台建置](M20_FOUNDRY_BUILD.md)，先取得受信任的 `snapshot.json` 和 `index.json` 摘要。來源工具不載入快照內的 Python 或執行腳本。它核對 `compiled.json` 的快照與宿主、玩家及 Windows 編輯器二進位摘要，同時逐檔比對封裝中的 `b3d/` 和 `game/`。缺少建置入口或快照不符時拒絕製作，不能用目前工作樹補檔。

```powershell
$name = 'foundry'
$out = ".runtime/m20/$name-authoring"
New-Item -ItemType Directory -Path $out -ErrorAction Stop
python -I -B scripts/m19_authoring.py pack --snapshot ".runtime/m20/$name-build/snapshot.json" `
    --snapshot-sha256 $env:SNAPSHOT_SHA256 --index ".runtime/m20/$name/packages/index.json" `
    --index-sha256 $env:INDEX_SHA256 --output "$out/source.zip"
if ($LASTEXITCODE) { throw 'pack failed' }
Copy-Item scripts/m19_authoring.py,scripts/check_m19_authoring.py,docs/game/M19_AUTHORING.md -Destination $out
Get-FileHash "$out/*" -Algorithm SHA256
```

來源 ZIP 不含啟動器。兩支 Python 工具採用標準函式庫，可單獨審閱與核對。交付時分別保存索引與各檔案的可信摘要。來源包和範例只供本機使用，`external_distribution=false`，不授予對外散布權。適用的套件邊界測試為 `python -B -m unittest tests.test_m19_authoring`。

在兩平台分別用同一組工具完成記憶體核心的第二階段驗收後，可用下列命令組裝獨立 ZIP。`--windows`、`--linux` 指定各平台產出的 `report.json`。交付工具核對編輯器、來源、索引、兩支工具的摘要、授權拒絕及兩份原生建置紀錄，附上離線說明和各檔案的摘要。結果採用 `release_id` 前八碼命名並拒絕覆寫。

```powershell
# 完整交付包使用 B3D-M19-lab-<版本前八碼>.zip，與純來源包分開保存。
python -I -B scripts/m19_delivery.py --folder $out --out dist `
    --windows windows/verified/report.json --linux linux/verified/report.json
```

## Foundry 本機驗收

[交付紀錄](M19_AUTHORING.json) 內含 `dist/B3D-M19-authoring-72725643.zip` 的 SHA-256、檔案大小、六份內檔摘要和兩平台建置結果。請先以可信紀錄核對外層 ZIP，再解壓查看 `authoring/README.md`。內附說明會帶入同版索引與編輯器的實際摘要，Windows 可用編輯器內附的 Python 完成組裝。

來源包收錄 175 個檔案，與該版四組研究所需輸入的聯集相符。Windows x64 與 Ubuntu WSL x86-64 各自在新目錄完成記憶體核心的來源讀取、補丁、規劃、未授權拒絕、明確授權建置和跨程序查驗。兩端的候選來源摘要一致，四份原生產物均可查驗，原始輸入未變。本次獨立交付驗收未量測速度，亦未以該包重跑完整宿主試玩。
