# Inlet 本機研究套件

Inlet 使用 `103cc69` 的凍結快照。兩種 ZIP 僅供本機研究，`external_distribution=false`。使用者需要同版索引與所在平台的原封編輯器，組裝步驟見[來源套件說明](M19_AUTHORING.md)。[雙平台驗收紀錄](M19_INLET.json)保留編輯器、研究工具、修訂、候選差異與執行檔摘要。

| 檔案 | SHA-256 |
| --- | --- |
| 同版 `packages/index.json` | `4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60` |
| `B3D-M19-authoring-c2404663.zip` | `38285fb620b9374bf8a319d45c3be38d2292b16e0db5aacfac34f1c880e47c1f` |
| `B3D-M19-lab-c2404663.zip` | `14469e5445075a088dbc493a35af4f0f9d255f43415c554be1ce00e8fb3a1704` |

已有可信組裝工具時，將 `authoring` ZIP 作為 `assemble --bundle` 的輸入。需要工具和說明時，核對 `lab` ZIP 摘要並解壓至新目錄，依照 `authoring/README.md` 操作。內附的 `authoring/source.zip` 和上表來源 ZIP 逐位元相同。

## 驗收結果

- 525 項快照中選出 297 份研究來源。逐項比對 [Estuary](M19_ESTUARY.md) 後，路徑集合相同，唯一改動為 `game/play/save.hpp`。Lua 與 nlohmann 的授權檔均保留。
- Windows x64 與 Linux x64 各在新目錄組裝。未授權建置都回報 `CAPABILITY_UNAVAILABLE`，沒有生成編譯產物。完成封裝後，另用 `lab` 內的工具和來源重新組裝，逐項核對每端的 297 份來源與 Windows 的 2,182 份、Linux 的 199 份編輯器清單檔案。
- 編譯範圍僅限 `memory` 模組。兩端四份輸入、候選摘要與差異均符合前版唯一核准的修改，即在 `MemoryBudget::stats()` 中加入 `result.holders.reserve(ledger_->allocations.size());`。兩端的基準和候選共四份 `memory_test` 均實際執行成功，涵蓋共用頁、寫入時複製、保留、暫存及配額。
- 未採用候選，未量測加速，也未在這次研究套件驗收中編譯十模組宿主。原封編輯器的多世界及地形驗收另見 [Inlet 編輯器報告](M20_INLET_EDITOR.md)。
