# Estuary 本機研究套件

Estuary 使用 `4cc1817` 的建置快照。以下兩個 ZIP 僅供本機研究，各自需要同版發行索引和所在平台的原封編輯器。組裝方式見[研究來源套件](M19_AUTHORING.md)。[雙平台驗收紀錄](M19_ESTUARY.json)列出來源、工具、編輯器、候選差異和測試執行檔摘要。

| 檔案 | SHA-256 |
|---|---|
| 同版 `packages/index.json` | `f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674` |
| `B3D-M19-authoring-870b9c65.zip` | `f8863d1cbdcfc31cb34f4766f7509f500d1fb5dd2c9deafa1d985212d0b880e0` |
| `B3D-M19-lab-870b9c65.zip` | `838d03dc28e2bd3bccd45e9e7e87ffee0232e7832a3fcab4c8850049a806e622` |

已有可信組裝工具時，可以直接使用 `authoring` 來源 ZIP 作為 `assemble --bundle` 的輸入。需要工具與說明時只需選用 `lab` ZIP。核對外層摘要後解壓，依 `authoring/README.md` 組裝。內層 `authoring/source.zip` 與上表的來源 ZIP 位元組相同。收據和本頁的摘要供查驗使用，任何新建置都須另行審閱和授權。

## 確認範圍

- 525 項快照中選取 297 份研究輸入。相較 Causeway，研究輸入只有 `game/world/generate.cpp` 變動，新增地形插值規則和版本標記。Lua 與 nlohmann 的 MIT 授權檔均隨包保留，內容未變。
- Windows x64 和 Ubuntu WSL2 的 Linux x64 先分別在新目錄以同版編輯器組裝。建立研究計畫後，不帶授權的建置均回覆 `CAPABILITY_UNAVAILABLE`，沒有生成可執行檔。完成驗收及封裝後，再用完整 ZIP 內的工具與來源重新組裝，核對兩端各 297 份輸入，以及 Windows 的 2,182 份和 Linux 的 199 份編輯器清單檔案。
- 記憶體驗收只針對 `memory` 模組的四份輸入。兩端的基準檔案與上次審閱版本相同。對照舊收據、計畫及差異後，只允許在 `MemoryBudget::stats()` 新增 `result.holders.reserve(ledger_->allocations.size());` 的候選。原始碼未改寫，沒有採用候選。
- 兩端皆實際執行基準與候選的 `memory_test`，四次皆成功，涵蓋共用頁、寫入時複製、保留、暫存與配額。這批測試未量測效能改善，也未建置十模組研究宿主或執行 M12 地形測試。
