# Harborlight 本機建置

Harborlight 以 [Foundry](M20_FOUNDRY_BUILD.md) 為前版，採同一份來源重建 Windows 與 Linux 的玩家、專服、編輯器和 SDK。使用前版已核對的 Windows Python 及 Linux 編輯器 shell 啟動器。原生版本、正式安裝器及 SDK 由新版來源建置。[研究來源包](M19_AUTHORING.md)維持獨立。

## 本輪變更

- 兩平台編輯器都啟用 `advanced`。Linux 沿用 CPU 光線查詢，M16 探針可在無視窗環境執行。Windows 維持 DXR 功能。兩平台的原生宿主在編輯器的 `.runtime/game/build/b3d-game.exe`，Linux 的同名檔為 ELF。
- 編輯器包含新版 M18 的 Blender 面板、客戶端及工作狀態同步。封裝後逐檔比對快照，另從包內執行面板回歸。
- Windows 主專案的編輯器與專服組使用 `-DB3D_PORTABLE_RELEASE=ON`。編譯時以 `/experimental:deterministic` 和 `/pathmap` 映射原始碼及建置路徑。獨立安裝器的 CMake 直接套用兩個映射，正式版和故障注入版分開建置。開發用啟動器的 `B3D_EDITOR_ROOT` 不進入發行版。

## 重建

依[本機候選環境](M20_LOCAL.md)準備兩端工具鏈。保留 `.runtime/m20/foundry/packages/`、`.runtime/m20/foundry-input/` 以及 [Foundry 整合摘要](M20_FOUNDRY_INTEGRATION.json)。在專案根目錄執行下列命令，每次使用新的英數名稱。兩平台的四步建置可以並行，每平台同一時間只執行一個步驟。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'harborlight2'
$tool = 'scripts/m20_tide.py'
python -B $tool capture --name $name --profile breakwater --previous foundry
if ($LASTEXITCODE) { throw 'capture' }
foreach ($step in 'editor','server','network','support') {
    python -B $tool $step --name $name --jobs 3
    if ($LASTEXITCODE) { throw "Windows $step" }
    wsl -d Ubuntu --exec python3 -B $tool $step --name $name --jobs 3
    if ($LASTEXITCODE) { throw "Linux $step" }
}
foreach ($step in 'pack','probe','cross','archive') {
    python -B $tool $step --name $name
    if ($LASTEXITCODE) { throw $step }
}
wsl -d Ubuntu --exec python3 -B $tool probe --name $name
if ($LASTEXITCODE) { throw 'Linux probe' }
python -B scripts/m20_tide_report.py ".runtime/m20/$name" --rebuilt ".runtime/m20/$name-build" --write
```

`pack` 比對兩端來源和編譯產物，驗證 Windows 編譯規則，再檢查原包。Windows 自建執行檔、動態庫和 SDK 靜態庫會搜尋候選建置資料夾名的 UTF-8 及 UTF-16LE 表示。另在空目錄僅放啟動器，確認缺少 `game/editor/launcher.py` 時回報 `CAPABILITY_UNAVAILABLE`。這些檢查不等同於跨目錄重編後的逐位元比較。

要複核既有候選，執行最後一行並移除 `--write`，名稱使用既有的 `harborlight`。檢查中斷恢復時使用 `scripts/m20_qa_fault_build.py`，從同一來源另建故障版。加上 `--verify-production` 會核對正式安裝器的來源、編譯器、Windows 路徑映射及兩版能力。故障版只供測試。
