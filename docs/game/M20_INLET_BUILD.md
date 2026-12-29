# Inlet 獨立建置

Inlet 在 Estuary 上加入[跨修訂存檔保護](M20_REVISION_SLOTS.md)。建置使用提交 `103cc69e5cef80dd23c84ac4d10d22cbb84d5fed`。[525 份輸入](M20_INLET_SOURCE.json)已逐項和 Git 封存、獨立工作目錄比對，快照 SHA-256 為 `02498da7489acbc4f8a6cc08e842e3cb80a542a5b19535c927e083e2d21844b2`。與 [Estuary](M20_ESTUARY_SOURCE.json) 相比，唯一改動為 `game/play/save.hpp`。

## Windows 陰影預檢

Windows 首輪在 D3D12 的 `moved_direct` 操作收到 `EXECUTION_FAILED`。原生宿主只回傳 `Host operation failed`，沒有更詳細的錯誤內容。保存原目錄後，在新目錄對同一組執行檔重新執行預檢，第二次通過。兩次請求只有請求 ID 和實例 ID 不同。這次失敗的根因尚未確定。

| 原始操作記錄 | SHA-256 |
|---|---|
| [首次失敗](M20_INLET_SHADOW_FAILED.json) | `b43981f34e416ef7641fc01e29c183bc0385175052cbcf670ba93a09e8b3f69c` |
| [重新執行](M20_INLET_SHADOW_RETRY.json) | `1e699f9add47adbfde74bde945deaa6f09050b8ed7253cedc30b559f82af55c2` |

## 版本核對

存檔處理不參與網路權威模擬指紋。此版要求與 Estuary 的六欄交握、存檔格式及回放格式完全相同。可攜的 `gate` 與 `lamp` 也必須分別保持原本的世界修訂和內容摘要。內建的 `coast` 另依玩家及專服檔案判定版本。存檔是否能沿用同一路徑取決於實際綁定，不以發行名稱推斷。

## 八包整合

主組發行 ID 為 `c24046637c2ae33eb7b86cd5ce55851536e23fe595943c786764d65eb330d41e`。Windows 與同機 WSL2 各自重編玩家、專服、SDK、編輯器並執行[封裝前預檢](M20_INLET_PREFLIGHT.json)。[整合報告](M20_INLET_INTEGRATION.json)包括八份原包、[外加場景](M20_INLET_M8.json)、六條編輯器試玩軌跡及網路測試。發行索引 SHA-256 為 `4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60`。其他摘要見[本機校驗清單](M20_LOCAL.sha256)。

每平台的產品內容只有玩家與編輯器內的試玩程式變動。兩平台的專服與客戶端程式各自和 Estuary 相同，兩版共用模擬識別 `6353937a916ecd75928119e724afd2d95a042820872c76a37ef5f55dc1d6ea69`。[四組新舊平台配對](M20_INLET_NETWORK.md)均使用命令列客戶端。隔離預覽通道第一代啟用 Estuary，第二代啟用 Inlet，第三代回退至 Estuary。

## 重現

取包含本輪驗收工具的版本，例如 `955a5d0`，並保留前版的 `.runtime/m20/estuary/packages/`、`.runtime/m20/estuary-input/` 和[整合紀錄](M20_ESTUARY_INTEGRATION.json)。先用 `python -B scripts/m20_verify_source.py inlet` 檢查工作樹，再依[建置命令](M20_CAUSEWAY_BUILD.md#本機重建)將名稱改為未使用的名稱，例如 `inlet2`，將 `--previous headland` 改為 `--previous estuary`。首次建置後才補上 Windows 陰影用戶端診斷，原本的錯誤紀錄沒有該組額外資料。

已有原始驗收目錄時，可直接核對來源及整合結果。

```powershell
python -B scripts/m20_verify_source.py inlet .runtime/m20/inlet-build/source
python -B scripts/m20_tide_report.py .runtime/m20/inlet --rebuilt .runtime/m20/inlet-build
```
