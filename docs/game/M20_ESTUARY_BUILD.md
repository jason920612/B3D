# Estuary 雙平台建置與驗收

本機預覽 `870b9c658df7ab636f1197eabf47f5701270bc79638a3dadf56866ff0ecc4a75` 以 Causeway 為前版。Windows 11 和同機 Ubuntu WSL2 各自編譯玩家、編輯器、專服及 SDK。這些檔案沒有正式發行簽章。

## 來源與產物

| 核對項目 | SHA-256 |
|---|---|
| [525 份建置輸入](M20_ESTUARY_SOURCE.json) | `f42ff174b5c789697ded58dc60550db26880b9c51076e88be8fabe7bc64fcb15` |
| [物理、駕駛權與照明預檢](M20_ESTUARY_PREFLIGHT.json) | `9b9e7318cb367cdb8e04ffb0895e70ee56c7239776d8374280ad19b960c2ec06` |
| [可攜世界](M20_ESTUARY_M8.json) | `1628bc3011d5f165402720e4fce1ab1ba8b5111b9f12c7409acfa3036622c40b` |
| [八包索引](M20_LOCAL.sha256) | `f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674` |
| [整合驗收](M20_ESTUARY_INTEGRATION.json) | `c9fa23618576577e783c5fd3f144d05f97c03aa06f1047640a1754ad53077d2c` |

原始提交 `4cc1817bccd066c9d64214d954c12c5d1e90e716` 的 Git 封存、當時工作樹及建置快照逐檔相同。相較 Causeway，變動為八份 Python 模組、三世界配方的建置工具及原生地形生成器。內建島嶼仍為 77 個節點。兩個外加場景的配方、glTF 和純場景摘要保持不變。可攜來源識別改變了世界修訂和附帶版本的內容摘要。

編輯器、玩家、專服與 SDK 在 Windows 各有 12、4、2、0 份產品檔變動，Linux 各有 13、5、2、0 份。八個產品經同輸入重新封裝，均與原包逐位元相同。這一步沒有第二次編譯原生程式。

## 實際運行

兩平台網路模擬識別均為 `6353937a916ecd75928119e724afd2d95a042820872c76a37ef5f55dc1d6ea69`，不同於 Causeway。請同步升級玩家與專服。Windows 及 Linux 分別通過 21、23 個產品命令，每端另有九個 SDK 命令。海島任務均在第 5,207 步返港。

隔離的預覽通道使用兩版實際產品。首代競爭由 Estuary 取得，第二代啟用 Causeway，第三代回退至 Estuary。勝方重送沒有增加代次，錯誤世界集合、錯誤前版和過期代次均遭拒絕。這次實驗未切換正式通道。

## 重建條件

建置工具採用提交 `396aeb9` 的版本。請用該版本的完整工作樹，並先執行 `python -B scripts/m20_verify_source.py estuary`。保留原版 `.runtime/m20/causeway/packages/`、`.runtime/m20/causeway-input/` 和 [Causeway 整合摘要](M20_CAUSEWAY_INTEGRATION.json)。依[完整建置命令](M20_CAUSEWAY_BUILD.md#本機重建)操作，將新名稱改為未使用的名稱，例如 `estuary2`，將 `--previous headland` 改為 `--previous causeway`。舊的固定暫存子目錄限制只適用於 Causeway。新工作區採用[平行可攜編譯](M20_PORTABLE_WORLDS.md)。

已留存首輪建置和原始驗收目錄時，可用下列命令覆核，無需重新封裝。

```powershell
python -B scripts/m20_verify_source.py estuary .runtime/m20/estuary-build/source
python -B scripts/m20_tide_report.py .runtime/m20/estuary --rebuilt .runtime/m20/estuary-build
```
