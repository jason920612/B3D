# B3D · 可程式化的 Blender 工作空間

B3D 讓人類與任何能執行 CLI 的 AI 共用版本化的 3D 世界。Windows x64 版提供自帶 Blender 的 full 與外接 Blender 的 core，兩者都帶有獨立 Python。一般創作無須安裝編譯器。

[下載 Windows x64 版與校驗碼](https://github.com/jason920612/B3D/releases/tag/v0.5.0) · [安裝指南](docs/M5_INSTALL.md) · [CLI 指令規格](docs/CLI_SPECIFICATION.md)

**遊戲引擎已進入本機預覽。** 可以先玩[燈塔小島](docs/game/M10_START.md)，或用 [CLI](docs/game/CLI.md) 同時推進多個世界、保存快照、比較分支及替換原生模組。Windows 和 Linux 均可[從全新檢出建立玩家、伺服器、SDK 和編輯器](docs/game/M20_BOOTSTRAP.md)，或在已有工作空間中[選擇要封裝的產品](docs/game/M20_LOCAL.md)。上方公開下載仍為 M5。詳見[實測結果與限制](docs/game/DELIVERY.md)和[物理與光線研究](docs/game/research/README.md)。

### 用 AI 開發與測試遊戲

**Jetty 獨立編輯器開發預覽** 已加入獨立的創作 CLI。把解壓目錄中的 `b3d.exe` 或 `b3d` 路徑交給 AI，即可從自己的專案目錄傳入 JSON 請求。先看[雙世界入門](examples/jetty/START.md)、[命令範例](docs/game/M20_JETTY_CLI.md)及[本機建置與驗收](docs/game/M20_JETTY.md)。此預覽另行封裝，Inlet 的玩家、專服與 SDK 不受影響。

| 想做的事 | 從這裡開始 |
|---|---|
| 讓 AI 一次查詢本機玩家、客戶端、專服、SDK、編輯器及創作命令 | [離線 CLI 目錄](docs/game/M20_CATALOG.md) |
| 在不同世界分別試用自編的 NPC 避障策略，再回退對照 | [選配評分器與雙實例範例](docs/game/M14_SWAP.md) |
| 讓 AI 只改寫 NPC 避障評分，逐步檢查差異、編譯與重播 | [三步研究範例](examples/scorer/README.md) · [離線來源包](docs/game/M19_SCORER_KIT.md) |
| 用一筆 CLI 任務把不同素材編譯成多個世界，查詢個別結果 | [Inlet 雙世界範例](docs/game/INLET_CLI.md) · [批次編譯](docs/game/M08_BATCH_COMPILE.md) · [97 個世界實測](docs/game/M20_INLET_EDITOR.md) |
| 進入海岸、塔門或路燈場景，駕車修復燈塔 | [Inlet 玩家指南](docs/game/INLET_PLAY.md) · [前版三個世界的畫面](docs/game/causeway/README.md) |
| 保留前版進度，測試升級、回退與跨平台回放 | [更新與回退](docs/game/M20_INLET_DELTA.md) · [存檔保護](docs/game/M20_INLET_SLOTS.md) |
| 用獨立 CLI 分組管理 65 個世界，重試時保留已完成的進度 | [多專服控制器](docs/game/M20_FLEET_PORTABLE.md) · [建置與驗收](docs/game/M20_FLEET_BUILD.md) |
| 讓不同終端共同試玩多個世界，斷線後接手 | [多世界派送、額度與續跑](docs/game/M19_SCALE.md) |
| 在試玩時把門的位置寫回場景，再用另一個 CLI 讀取 | [編輯器回寫](docs/game/M18_WRITEBACK.md) |
| 檢視原始碼、提出修改、核准後編譯候選 | [來源與建置](docs/game/M19_SOURCE.md) · [獨立研究套件](docs/game/M19_AUTHORING.md) |
| 比較新舊引擎，檢查失敗案例並回退 | [Windows 完整宿主](docs/game/M19_FULL.md) · [Linux 研究流程](docs/game/M19_LINUX.md) |

![使用 B3D 產生的燈塔小島](docs/images/lighthouse.png)

## M5 安裝與跨版本接手

第一次使用請讀 [從零建造燈塔](docs/M5_START.md)。解壓整個套件後，在有 b3d.exe 的資料夾開啟 PowerShell。確認引擎與套件狀態後再建立工作空間。

```powershell
.\b3d.exe --version
.\b3d.exe doctor --verify --json
.\b3d.exe engine discover --json
```

| 需要完成的事 | 指南 |
|---|---|
| 安裝、驗證、切換或移除 | [安裝管理](docs/M5_INSTALL.md) |
| 登錄其他 Blender 與診斷版本 | [引擎共存](docs/M5_ENGINES.md) |
| 預測相容性、轉換到新副本 | [專案遷移](docs/M5_MIGRATION.md) |
| 重建套件與查詢上游來源 | [發行建置](docs/M5_BUILD.md) · [元件清單](docs/M5_NOTICES.md) |

下列 M1–M4 章節保留開發者工作流程。使用可攜套件時可以 b3d.exe 執行相同 CLI 指令。編譯示範引擎與重新產生開發驗收報告需要另備原始碼、工具鏈及相應資料。

從 [快速開始](docs/QUICKSTART.md) 了解基本環境，從 [進度表](docs/PROGRESS.md) 查看已驗證範圍。設計規格中的完整指令表包含未實作的目標，請以本機 `.\b3d.cmd capabilities --json` 查詢支援清單。

## M4 從原始碼到引擎候選

兩條建置路線分別驗證。需要新增內建 Geometry Nodes 類別時，請讀 [Blender 本體開發](docs/M4_CORE.md)。想先走過一次小型 C++ 演算法的編譯、驗證與回退，使用 [原生道路擴充示範](docs/M4_QUICKSTART.md)。擴充版在獨立副本部署 DLL，原來的 Blender 執行檔維持不變。

在工作空間內執行 `.\b3d.cmd engine list --workspace <工作空間路徑> --json` 查詢已登錄版本與通道。長時間建置可透過 `engine jobs` 列出，再用 `task get <任務識別碼>` 讀取結果。切換通道前須通過該候選要求的驗證。回退通道不會將新版檔案轉換回舊格式。

[來源分支與補丁](docs/M4_SOURCE.md) · [建置](docs/M4_BUILD.md) · [原生擴充](docs/M4_EXTENSION.md) · [驗證](docs/M4_VALIDATION.md) · [通道與回退](docs/M4_CHANNELS.md)

## M3 從空白場景建立模型

在 PowerShell 進入專案根目錄後，選用一個尚未建立的工作空間。這段操作會儲存實際的 Blender 原生檔。後續終端使用同一工作空間路徑便能接手。

```powershell
$ws = '.\first-studio'
.\b3d.cmd workspace init studio --path $ws --json
.\b3d.cmd scene create --name Studio --workspace $ws --json
.\b3d.cmd mesh cube --scene Studio --name Block --size 2 --workspace $ws --json
.\b3d.cmd scene inspect --scene Studio --workspace $ws --json
```

| 想完成的事 | 操作說明 |
|---|---|
| 生成動力雕塑，重開模型及查看動畫 | [跨模組示範](docs/M3_QUICKSTART.md) |
| 保存場景、一次提交多步驟、處理版本衝突 | [一般場景](docs/M3_SCENES.md) |
| 連同來源、工具與模擬搬移專案 | [工作空間攜出](docs/M3_BUNDLE.md) |
| 查詢原生能力、建模、取景和匯出 | [創作與原生操作](docs/M3_CREATIVE.md) |
| 讓另一個終端使用自訂網格生成器 | [工具與工作流](docs/M3_TOOLS.md) |
| 局部重算與比較軌跡 | [物理與動畫](docs/M3_SIMULATION.md) |

## M2 雙城示範

在專案根目錄執行 `python scripts/m2_demo.py` 可建立並核對兩座城市。海港城和果園城共用一版外牆材質，海港城的個別覆寫及鄰棟編輯不會改變果園城。查詢本機已生成的工作空間可使用以下指令。

```powershell
$ws = '.\demo\m2\journey\workspace'
.\b3d.cmd world list --workspace $ws --json
.\b3d.cmd collab status --workspace $ws --scene harbor_main --json
```

[示範與接手](docs/M2_QUICKSTART.md) · [開啟 GUI 協作](docs/M2_COLLAB.md) · [批次與資源](docs/M2_BATCH.md) · [資產與搬移](docs/M2_ASSETS.md)

## M1 單城擴建示範

假設工作空間已有一座人口 1,000 的城市。設計師手動把西區第一棟樓的外牆改成藍色，AI 要把人口改成 1,200，另一位操作者正調整另一個世界的燈光。

1. AI 載入 [城市定義](examples/city/world.json)，要求預估受影響的生成節點與覆寫衝突，場景保持原狀。
2. 確認執行範圍後，AI 交付一份有版本的計畫。系統在資源允許的範圍內並行重建。
3. 提交前檢查人工變更。保留仍可套用的覆寫。遇到相互衝突的編輯時，保存兩份成果供解決。
4. AI 取回變更摘要與預覽。另一個 CLI 用戶端可依任務與版本接續工作。

Windows 的 PowerShell 可從專案根目錄直接執行示範。執行前請確認引擎探測結果的 `available` 為 `true`。

```powershell
.\b3d.cmd engine list --json
python scripts/demo.py
```

示範程式透過獨立 CLI 程序建置並核對成果。首次寫入 `demo`，已有資料時另建執行目錄。逐步操作及取得實際任務 ID 的方法見 [快速開始](docs/QUICKSTART.md)。

## 閱讀路線

| 要回答的問題 | 文件 |
|---|---|
| 已決定什麼，哪些仍屬提案 | [產品願景](docs/VISION.md) · [設計原則](docs/DESIGN_PRINCIPLES.md) |
| 如何在世界中使用自訂生成器 | [世界工具與參數重建](docs/M5_WORLD_TOOLS.md) |
| 如何驗收發行包及核對整份計畫 | [雙版本驗收](docs/M5_VERIFICATION.md) · [P01–P13 追溯](docs/M5_TRACE.md) |
| 各模組如何協作，誰持有資料 | [架構](docs/ARCHITECTURE.md) · [資料與資產](docs/DATA_MODEL.md) |
| 如何定義可重建的世界 | [程序化世界](docs/PROCEDURAL_WORLD.md) · [範例](examples/city/world.json) |
| AI 如何探索、執行、觀察與復原 | [CLI](docs/CLI_SPECIFICATION.md) · [操作協議](docs/COMMAND_PROTOCOL.md) · [協議結構](schemas/protocol.schema.json) |
| 多個 AI 與人如何共同工作 | [協作](docs/COLLABORATION.md) · [並行](docs/PARALLEL_EXECUTION.md) · [資源](docs/RESOURCE_MANAGEMENT.md) |
| 如何新增能力、替換與編譯 Blender | [擴充系統](docs/EXTENSION_SYSTEM.md) · [引擎](docs/ENGINE_SYSTEM.md) |
| 先做什麼，做到哪裡算完成 | [開發計畫](docs/ROADMAP.md) · [端到端驗收](docs/ACCEPTANCE.md) |

開發者請先讀 [AGENTS.md](AGENTS.md) 和 [M1 模組介面](docs/M1_INTERFACES.md)。
