# Foundry 本機建置流程

Foundry 延續 [Breakwater 的兩平台四產品建置](M20_BREAKWATER_BUILD.md)。本機 Windows 與 Ubuntu WSL 各四個產品已從同一份來源建置並通過[非圖形整合驗收](M20_FOUNDRY_INTEGRATION.json)。此紀錄限於本機候選，未對外發行。

## 本機成果

| 資料 | 識別值 |
|---|---|
| 發行 ID | `72725643fe86b3b4bcca822a2f14e34e1a96be3156ac26e3273318cfdae332fc` |
| `packages/index.json` SHA-256 | `80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b` |
| 494 項輸入的 `snapshot.json` SHA-256 | `28fc64e27e219515f650576d23ee32f4e17dc16fdac8fbd572b66c03f4aa6c7b` |
| `rebuilt.json` SHA-256 | `d32ab12503bea98ca3bcb584029e7e45adec293b9601f234fdcf51b85c70935e` |
| `integration.json` SHA-256 | `31272bdf86c62c7b6accf3d27789e29f73071171eac4d0ff151efe03a38c4e99` |

Windows 21 項與 Linux 23 項產品命令通過，存檔續玩和重播的終態一致。兩端編輯器都以 7、11、19 三個種子試玩兩個世界。harbor 在第 5,200、5,209、5,206 步完成，orchard 在第 5,263、5,257、5,270 步完成，兩端每組位置軌跡相符。兩端 SDK 各九項命令通過。與 Breakwater 相比，Linux SDK 產品檔案不變，Windows SDK 包只變更正式安裝器。

雙城測試和 Windows、Linux 任意一端作為玩家或專服的四組配對均通過。新版 `simulation_digest` 為 `1537ef1c5cf801333c5460d94bad90f08b72a9ca9d8de5dd9b63a88d65241a2f`，與 Breakwater 不同，應同步更新專服與玩家連線程式。本機通道的升級、拒絕和還原測試通過。八包從同一批產品檔案重新封裝後逐位元一致，另見[第二份隔離重編](M20_FOUNDRY_REBUILD.md)。

## 共用來源

在專案根目錄使用全新的英數名稱。準備好前版的 `.runtime/m20/breakwater/packages/`、`.runtime/m20/breakwater-input/` 和 [Breakwater 整合摘要](M20_BREAKWATER_INTEGRATION.json)。同名的舊候選、建置記錄和暫存輸入都會阻止覆寫。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'foundry2'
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
