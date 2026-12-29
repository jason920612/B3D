# Harborlight 本機建置

Harborlight 以 [Foundry](M20_FOUNDRY_BUILD.md) 為前版，採同一份來源重建 Windows 與 Linux 的玩家、專服、編輯器和 SDK。使用前版已核對的 Windows Python 及 Linux 編輯器 shell 啟動器。原生版本、正式安裝器及 SDK 由新版來源建置。[研究來源包](M19_AUTHORING.md)維持獨立。

## 本機結果

[整合摘要](M20_HARBORLIGHT_INTEGRATION.json)記錄 Windows x64 與 Ubuntu WSL x64 兩端的發行物、模組、網路交握與試玩結果。候選與原始報告位於 `.runtime/m20/harborlight/`，快照在同層 `harborlight-build/`。這次驗收未對外發行。

| 資料 | 識別值 |
|---|---|
| 發行 ID | `6206af897bf7758bf2f1b6be723a57b9d811b0f23f84f7a068117a7c3355bb6a` |
| `packages/index.json` SHA-256 | `36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d` |
| 494 項輸入的 `snapshot.json` SHA-256 | `614295af91e9b29fb028d142e9d9332014625133ccabe1452526c31cb31a54a6` |
| `rebuilt.json` SHA-256 | `31c32cbf6d8cc6caa53d0cea46a3a08e39b9633befa6c9bf9af2a978fe147334` |
| `integration.json` SHA-256 | `33faf58552a76d07eff7a71ddbf21c26aa773d11a1ae7752c7f6b636af0e0caa` |

Windows 21 項、Linux 23 項產品命令通過。兩平台均能續玩存檔、重播燈塔任務並得到相同終態。編輯器以種子 7、11、19 試玩，harbor 分別在 5,200、5,209、5,206 步完成，orchard 在 5,263、5,257、5,270 步完成。逐步位置摘要跨平台一致。兩平台各九項 SDK 命令通過。發行通道及八個產品從相同檔案重封均通過，另見[隔離重編](M20_HARBORLIGHT_REBUILD.md)。

雙城以及玩家與專服的四種平台配對均成功。與 Foundry 相比，網路版本、物理設定、動作及結構描述摘要不變。因連線模擬的來源指紋包含 `advanced`，修改探針後 `simulation_digest` 變為 `fb8615d373514c6cd75e979cd1ca555b054dd4efb7d37c230bd3e06c2374e8ac`。請同步更新客戶端及專服，詳見[前版切換驗收](M20_HARBORLIGHT_UPDATE.md)。

Windows 的 14 份原生產品檔案均未檢出建置資料夾名稱，單獨取出啟動器的缺檔測試通過。Linux SDK 產品檔案與前版完全相同，Windows SDK 包僅安裝器有變更。兩端編輯器各有三份 Python 檔更新，分別為 `blender.py`、`client.py` 及 `parity.py`。[M18 原封回歸](M18_HARBORLIGHT.md)涵蓋 Windows CLI、Tk 與 Blender 三個入口。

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
