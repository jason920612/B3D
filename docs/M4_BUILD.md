# M4 · 由已鎖定的原始碼建置候選

建置只會新增候選，不會切換工作空間通道。每次編譯前先檢查來源、工具鏈、磁碟和快取狀態。只使用可信任的原始碼及本機工具鏈，CMake 和編譯後的原生程式可使用目前帳戶所具備的權限。

## 兩種建置

| 設定 | 必要輸入 | 實際交付 |
|---|---|---|
| `release`，預設 | Blender 原始碼、匹配平台的相依程式庫、CMake、Ninja 及 C++ 工具鏈 | CMake Release 組態建置並安裝的 Blender 本體，外加當次安裝清單列出的執行資源 |
| `extension` | 原生道路工具的 `road.cpp` 和 `b3d_road.py`、可攜 Blender 基準、MSVC x64 及 Windows SDK | 編譯道路 DLL，將 DLL 及啟動腳本加入全新 Blender 副本，保留基準執行檔的位元組 |

兩個設定獨立失敗和回報。缺少 Blender 原始碼不會改走擴充路線，擴充編譯也不會更改 Blender 本體。

## 用現有來源分支建置

在專案根目錄的 PowerShell 執行。以下假設工作空間及 `city-dev` 原始碼分支已經存在。首次建立與修改分支見 [原始碼指南](M4_SOURCE.md)。

```powershell
$ws = '.\engine-lab'
$src = (.\b3d.cmd engine source --workspace $ws --engine city-dev --json | ConvertFrom-Json).result
$base = $src.source_digest
$check = (.\b3d.cmd engine build city-dev --workspace $ws --profile release --base $base --preflight --json | ConvertFrom-Json).result
$check
if ($check.available) {
    $job = (.\b3d.cmd engine build city-dev --workspace $ws --profile release --base $base --jobs 8 --async --json | ConvertFrom-Json).result
    .\b3d.cmd task get $job.task_id --workspace $ws --json
}
```

`--base` 固定指定修訂。省略時由提交者取得該分支當下的快照，背景程序不會再依名稱追蹤更新。成功回覆提供不可變的 `build_id`、`path`、`source_digest`、`log` 和 `manifest`。相同產物重建時可回傳已登錄的同一建置 ID，日誌仍指向本次執行。檢驗失敗的候選不能啟用。提交引擎測試時，若建置含示範的原生道路節點，須使用 `city-node` 專項驗證。

## 可重用編譯快取

本機基準使用 `.runtime/m4/config.json`。其 `source` 是未改寫的 Blender 來源樹。來自該目錄的分支沿用設定的 `worktree`、`cache`、`install` 三個獨立目錄，其他來源使用工作空間下由來源路徑區隔的快取。每次同步只更新內容改變的檔案，保留其他檔案的時間戳，讓 Ninja 使用相依圖判定是否重編。已不在新修訂的舊檔移入本次建置的 `superseded` 目錄。若快取正在由另一個程序使用，預檢會回覆 `busy`，實際建置會回報 `RESOURCE_EXHAUSTED`。同一工作樹的多次編譯應依序進行。

本機設定以 Blender 4.5.18 的 `blender_lite.cmake` 作為起點，使用 Release、MSVC `/Od /DNDEBUG`，保留 Python 且關閉 Vulkan。此設定為本機功能驗證裁剪了多項功能，例如 Cycles。比較時應依當次 `manifest.json` 的 `preflight.config.args`、CMakeCache 與實測能力判斷，不能直接推論官方完整版的功能或效能。

Windows 的 `vcvars` 指向 Visual Studio 開發環境的 `vcvars64.bat`，`libdir` 指向解開的 Windows x64 相依資料。對於未採用本機基準設定的其他 Blender 來源，可用 `B3D_VCVARS` 和 `B3D_LIBDIR` 指定這兩項。CMake 和 Ninja 需可在 PATH 中找到。預檢列出缺件，編譯器可用性及更細部的相依相容性仍須以 configure 和 compile-install 結果為準。初次建置預留快取 24 GiB，暖快取 4 GiB，另為候選預留 2 GiB，實際需求會因配置改變。並行數由 `--jobs` 或本機設定限制，超過邏輯處理器數會拒絕。

## 出錯與重試

- 每次工作使用 `.b3d/forge/builds/<唯一目錄>`，建置資訊及實際指令寫入 `manifest.json`，編譯器輸出見 `build.log` 或 `extension.log`。失敗時使用 `error.details.log` 定位檔案和行號。修正後從新摘要重建即可。取消會在階段切換或候選發布前確認，執行中的 CMake 步驟不會被強制終止。
- 本體由 CMake 安裝清單複製到該候選的 `runtime`，排除舊安裝目錄殘留。登錄時驗證執行檔，記錄原生函式庫與啟動腳本摘要。來源在編譯前和發布前都要符合快照。通道啟用另有測試門檻。
- 啟動輔助程序時使用白名單環境及獨立暫存路徑，並隱藏 Windows 編譯程序。這些措施不能取代作業系統沙箱。編譯未知來源前應先在獨立、受限制的環境審查。
- 以 `$env:B3D_TEST_COMPILER='1'` 執行 `python -m unittest tests.test_forge_build -v` 可用小型 C++ 樣本檢查建置介面。此測試不會將樣本加入引擎目錄，也不能充當 Blender 原始碼建置、專項或切換驗收。

## 本機編譯證據

本機以 Blender 4.5.18 原始碼、MSVC 14.44.35207、Windows SDK 10.0.26100.0 和 12 個並行工作執行[道路節點案例](M4_CORE.md)。含錯修訂更新兩個原始碼檔案，編譯器在 `node_geo_mesh_primitive_grid.cc` 第 88 行以 C1189 回報 `B3D_INTENTIONAL_COMPILE_ERROR`。修正修訂只更新一個原始碼檔案，重用同一份基準快取完成 158 項 Ninja 工作。候選執行檔已登錄並指定 `city-node` 為必要測試。建置報告可從本機 `demo/m4/core/report.json` 的 `steps` 追溯，使用時以實際的建置 ID、日誌及測試證據為準。
