# Foundry 本機建置流程

Foundry 延續 [Breakwater 的兩平台四產品建置](M20_BREAKWATER_BUILD.md)。這份流程說明如何建立新候選，未經實際建置與驗收的候選不能視作發行成果。

## 共用來源

在專案根目錄使用全新的英數名稱。準備好前版的 `.runtime/m20/breakwater/packages/`、`.runtime/m20/breakwater-input/` 和 [Breakwater 整合摘要](M20_BREAKWATER_INTEGRATION.json)。同名的舊候選、建置記錄和暫存輸入都會阻止覆寫。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'foundry'
$tool = 'scripts/m20_tide.py'
python -B $tool capture --name $name --profile breakwater --previous breakwater
if ($LASTEXITCODE) { throw 'source capture' }
Get-FileHash ".runtime/m20/$name-build/snapshot.json" -Algorithm SHA256
```

`--profile breakwater` 選擇完整重編，`--previous breakwater` 指定比對及沿用執行環境的前版。後續步驟從 `profile.json` 讀取這兩項設定。新名稱重跑時也要在 `capture` 指定兩項，避免套用舊的 Tide 基準。

`source/` 收錄 `game/` 和 `b3d/`，略過 Python 快取。另含 SDK 文件 `docs/game/M20_SDK.md` 與 `docs/game/MODULES.md`、建置入口 `scripts/build_m6.ps1`、`scripts/build_game.ps1` 以及圖形測試來源 `tests/test_m10_graph.cpp`。每個相對路徑與檔案摘要記在 `snapshot.json`。兩平台使用此快照，編輯器 CLI 與範例也從這裡複製。若編輯器來源異動，需另取新名稱重新建置。此模式禁止單獨替換編輯器。

## 八包及選用研究套件

接續 [Breakwater 重建指令](M20_BREAKWATER_BUILD.md#從工作樹重建) 的第一個 `foreach` 迴圈，保留上方的 `$name`。兩端各自重編 `editor`、`server`、`support`，驗證 `network` 後再 `pack`。Linux 發行組保留 SDL 玩家。研究專用的 `B3D_RESEARCH_HOST_ONLY` 維持關閉。玩家、編輯器、專服、SDK 都採用正式安裝器。

封裝後分別執行兩平台的 `probe` 及跨平台的 `cross`、`archive`，最後執行 `scripts/m20_tide_report.py` 並指定相同的 `--rebuilt` 建置目錄。驗收會逐檔比對兩端編輯器內容，拒絕額外的原生研究程式、建置腳本及記憶體探針。保留第三方授權來源及 SDK 標頭、範例的必要檔案，按快照核對。

[M19 研究來源包](M19_AUTHORING.md)另行產生，需使用該次快照與八包索引各自的可信 SHA-256。研究目標 `memory_test` 與 `m19_memory_probe` 只在隔離研究環境編譯，不能加入遊戲產品。
