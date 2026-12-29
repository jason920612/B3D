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
