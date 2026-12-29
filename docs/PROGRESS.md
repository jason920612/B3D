# 開發與驗收紀錄

## M7–M20　獨立遊戲與工具預覽

[Jetty 獨立編輯器](game/M20_JETTY.md)已將避障評分器和雙視圖原點切換納入 Windows、Linux 本機套件。從任意目錄可呼叫隨附的 `b3d`，用[一筆批次](../examples/jetty/START.md)編譯兩個世界。[兩端的 CLI 驗收](game/M20_JETTY_TEST.md)另實測單獨更換西側實例的策略，以及只重設海岸視圖的歷史。仍沿用 Inlet 的四產品預覽，未切換正式發行通道。

Inlet 已解壓的四種產品可用[可攜式 CLI 目錄](game/M20_CATALOG.md)查詢。將 `catalog.pyz` 放在四個產品目錄旁，以 Python 3.11 以上執行 `python -I -S catalog.pyz --compact`。此工具另行製作，原離線 ZIP 未包含它。Windows 與 Linux 原包另已驗證[錯誤碰撞資料在建立玩家前被拒](game/M15_COLLISION_JOIN.md)。

開發版加入[可替換的 NPC 避障評分器](game/M14_SWAP.md)。Windows 及 [Linux](game/M14_SWAP_LINUX.md) 均可按實例切換。評分器需要另行編譯，不在 Inlet 內。

**存檔提醒**　[Inlet c2404663](game/INLET_PLAY.md) 已包含[跨修訂存檔保護](game/M20_INLET_SLOTS.md)。不同世界或修訂會分槽保存。同版進度仍可覆寫，若要保留原進度，請另選新檔名。回退到 Estuary 後仍適用舊規則。

Windows 與 Linux 玩家已走完燈塔任務，另有原生伺服器、SDK 和編輯器封裝。[交付紀錄](game/DELIVERY.md)區分已驗證範圍、未達標項目和待補實機驗收。

[Inlet 八包](game/M20_INLET_BUILD.md)僅變動兩平台玩家及編輯器的試玩程式。[雙平台編輯器](game/M20_INLET_EDITOR.md)編譯的 97 個世界逐項吻合 Estuary。[相鄰版本升級與回退](game/M20_INLET_DELTA.md)涵蓋下載中斷及安裝切換失敗。[跨平台網路測試](game/M20_INLET_NETWORK.md)使用同機回環的命令列客戶端。

[Estuary 870b9c65](game/M20_ESTUARY_BUILD.md) 已將地形插值修正與多世界批次編譯納入雙平台封裝。兩端的[原封編輯器](game/M20_ESTUARY_EDITOR.md)均完成 97 個世界的首次編譯。更新時兩個故意提供錯誤輸入的世界保留了原版。可依[雙世界範例](game/ESTUARY_CLI.md)在新工作空間試用，或組裝[同版研究套件](game/M19_ESTUARY.md)。

[Causeway b9b07bbf](game/M20_CAUSEWAY_WORLDS.md) 已產生兩平台共八個[本機候選包](game/M20_CAUSEWAY_BUILD.md)，另有 297 份來源的 [AI 研究套件](game/M19_AUTHORING.md)。[索引及各檔摘要](game/M20_LOCAL.sha256)供離線核對。此版支援[受限玩家邀請](game/M15_PLAYER_LINK.md)，本機回環測試不代表跨實體機器驗收。穩定版仍需[實機資格](game/M20_QUALIFICATION.md)及正式授權。

[Headland 9a535727](game/HEADLAND_PLAY.md) 已完成[雙平台八包建置](game/M20_HEADLAND_BUILD.md)。原包玩家通過[雙向存檔與回放](game/M20_HEADLAND_PROFILE.md)。[差分更新與回退](game/M20_HEADLAND_DELTA.md)合計少傳輸 41.48%。Seawall 與 Headland 的玩家和專服不能混用。

另有[獨立多世界 CLI](game/M20_FLEET_PORTABLE.md)，Windows 和同機 WSL2 各以三組專服管理 65 個世界。[驗收結果](game/M20_FLEET_BUILD.md)包含重送不重複推進的測試。更大規模的[登記測試](game/M20_FLEET_TEST.md)只運行首尾兩組。

### Causeway 離線包與後續開發

[離線套件與驗收結果](game/DELIVERY.md)包含雙平台八包、[玩家指南](game/CAUSEWAY_PLAY.md)及[研究環境組裝方式](game/M20_AUTHORING_SETUP.md)。兩端從最終 ZIP 交換回放，5,602 步一致。

封裝後，主分支加入 [M12 地形插值修正](game/M12_INTERPOLATION.md)。兩端在標準與低地測例新建世界時，修訂識別碼一致。原版世界保留歷史，首次重建時重算既有分格。修正會改變網路指紋，請使用同版玩家與專服。重現 Causeway 時請按[來源核對步驟](game/M20_EVIDENCE.md)取出凍結版本。

主分支的 [M8 批次編譯](game/M08_BATCH_COMPILE.md)可在一個任務內選用各世界自己的來源，按目標順序分頁查詢。新版封裝已用它[平行建立兩個世界](game/M20_PORTABLE_WORLDS.md)。[相對貼圖實測](game/M08_PORTABLE_BLEND.md)與[原生玩家載入](game/M08_PORTABLE_NATIVE.md)涵蓋從 Blender 到離線執行的流程。這些編譯器改動尚未打入既有的 Causeway 離線包。

### 從 Headland 到 Causeway 的主分支進度

| 階段 | 已提交的變更 |
|---|---|
| M9 | [三軸旋轉與兩扇門同時接觸](game/M09_ROTATION_DYNAMIC_TEST.md)，接觸區仍採單點近似。 |
| M9 | [可選的分島解算器](game/M09_BLOCK.md)與原解算器在 634 步回放中位置和事件一致。每島最多 128 列。 |
| M10 | [混音與循環](game/M10_AUDIO.md)可跨呼叫與存檔接續。無聲與記憶體混音的 5,207 步玩法摘要相同。 |
| M12 | [傳送後丟棄過期回覆](game/M12_LATE.md)。[雙鏡頭測試](game/M12_VIEWS.md)早期並行三輪超時。低負載下提交時間第 95 百分位由 0.5775 毫秒降至 0.1832–0.1964 毫秒，每輪仍有 14 幀超過 2 毫秒。 |
| M14 | [海島道路與單線橋預約](game/M14_ISLAND.md)、[人群落點碰撞檢查](game/M14_LANDING.md)。 |
| M15 | [跨服移交與程序重啟](game/M15_TRANSFER.md)已測試兩次中斷，尚未模擬整機斷電。 |
| M19 | [十組原生模組](game/M19_MODULE_IMPACT.md)共開放 78 份來源。[Linux 十模組實編](game/M19_AUTHORING.md)與雙世界音訊驗收已通過。物理查詢補丁已在兩平台實編，尚未通過全部領域驗收。 |
| M20 | [玩家多世界入口](game/M20_PLAYER_ENTRY.md)可選路燈、塔門和內嵌海岸，沿用海島任務。整合版兩端各 21,223 步一致。 |
| M20 | [Causeway 原包玩家](game/M20_CAUSEWAY_PLAYERS.md)交換存檔與回放。[八包升級與回退](game/M20_CAUSEWAY_DELTA.md)節省 39.87% 傳輸量，重新啟用後三個世界都能續玩。 |
| M20 | [四產品雙平台演練](game/M20_FIELD_CAUSEWAY.md)核對 220 份證據。Windows 與 WSL2 共用硬體，獨立機資格為 0/8。 |
| M20 | [本機穩定通道](game/M20_STABLE.md)已接入[八格實機複驗](game/M20_QUALIFICATION.md)和[三方簽核](game/M20_APPROVAL.md)。隔離交易測試使用合成資格。Headland 仍缺獨立實機和正式簽核。 |

### 前版預覽

[Seawall 489a94d4](game/SEAWALL_PLAY.md) 的[八個產品包](game/M20_SEAWALL_BUILD.md)已納入碰撞、駕駛權與光照修正。Windows 與同機 WSL2 可[互換駕駛座存檔與碼頭回放](game/M20_SEAWALL_PROFILE.md)。[從 Harborlight 升級與回退](game/M20_SEAWALL_UPDATE.md)保留新舊兩份進度。多人遊戲需同時更新玩家與專服。此版仍屬本機預覽。

[Harborlight 6206af89](game/HARBORLIGHT_PLAY.md) 已交付本機八包與[同版研究套件](game/M20_AUTHORING_SETUP.md)。[兩次建置](game/M20_HARBORLIGHT_REBUILD.md)的 2,315 個產品檔一致。後續[碰撞、駕駛權及光照修正](game/M11_COMBINED.md)已完成開發版合併測試。

[Foundry 72725643](game/FOUNDRY_PLAY.md) 已交付本機八包及獨立研究套件。可查閱[驗收與限制](game/M20_EVIDENCE.md)、[跨平台存檔](game/M20_DOCK_PROFILE.md)及[從全新檢出建置](game/M20_BOOTSTRAP.md)。[後續編輯器實測](game/M18_MATRIX.md)的 244 種配對已通過，使用的開發修正未納入這份包。

前版 [Breakwater 0816f1cf](game/M20_BREAKWATER_BUILD.md) 已整合[雨天碼頭與雙視角](game/BREAKWATER_PLAY.md)、骨架投影與三種選配物理模型。[驗收紀錄](game/M20_EVIDENCE.md)包含前版 Tide 的升級、存檔與重播。穩定通道尚未開放。

### 後續開發進度

[Headland 建置來源](game/M20_EVIDENCE.md)包含[從 M5 烘焙的海島](game/M10_ISLAND.md)、[即時連線與預測](game/M15_LIVE.md)和[選配三維液槽](game/M17_VOLUME3D.md)。液槽的兩平台 [2,222 步核對](game/M17_VOLUME3D_CROSS.json)一致，部分壓力案例的耗時仍超出 60 Hz 預算。另有[可攜差分更新器](game/M20_DELTA_PORTABLE.md)及[獨立主機驗收流程](game/M20_INDEPENDENT.md)。這些開發成果未納入 Seawall 離線 ZIP。

[Windows 完整宿主](game/M19_FULL.md)完成記憶體統計查詢優化的試玩與效能驗收。私人預覽切換及回退後，舊局仍沿用各自的版本。[Linux 有序搜尋](game/M19_LINUX.md)通過獨立碰撞測試，完整宿主另列為探索驗證。

[M19 多世界試玩](game/M19_SCALE.md)已在本機跑完 65 個世界。分 9 頁派送，同時最多 8 局。另一次多終端測試中，取消後續跑保留已完成的結果，六個案例各發布一次。[來源套件](game/M19_AUTHORING.md)與[封裝時的研究證據複驗](game/M20_RESEARCH.md)分開記錄。這些變更尚未納入上面的 Breakwater 預覽包。

## M6　無視窗多世界核心

Windows x64 原始碼版已提供原生宿主、工作程序、十項 CLI 操作及可重現範例。見[操作指南](game/M06_START.md)、[逐項驗收與限制](game/M06_RESULTS.md)及[效能量測](game/M06_BENCH.md)。M5 發行包未變更。

[開發總表](game/README.md) 追蹤後續 M7–M20 交付條件。[物理研究](game/research/README.md) 記錄討論、算例與待驗假設。

## M1　可重建城市 · 本機示範已驗收

單機 Windows、Python 3.11、Blender 4.5.18 LTS，使用外接可攜版執行檔。現有工作目錄保留引擎及示範成果，兩者不納入原始碼套件。完整安裝步驟見 [快速開始](QUICKSTART.md)。

| 工作 | 狀態 | 驗收焦點 |
|---|---|---|
| P01 操作入口 | M1 通過 | CLI 發現、旗標與結構化輸入等價 |
| P02 版本與資產 | M1 通過 | 工作空間持久化、跨世界提交、同世界衝突 |
| P03 Blender | M1 通過 | 取得可攜版、探測、建立原生場景、重開拍攝 |
| P04 背景任務 | M1 通過 | 跨終端接手、取消、重試、冪等發布 |
| P05 城市 | M1 通過 | 兩區、六個算子、兩個材質、人工覆寫、失去目標時保留已提交成果 |

### 驗收結果

在 PowerShell 設定 `$env:B3D_TEST_BLENDER='1'` 後執行 `python -m unittest discover -s tests`，35 項通過，含 Blender 重開與多視角拍攝。任務故障與取消部分使用受控測試替身。另以 [示範程式](../scripts/demo.py) 啟動四次真實非同步建置，保存兩個世界及兩版城市。以 [場景檢查程式](../scripts/check_scene.py) 獨立重讀原生檔。

- A05 的城市情境確認原十棟的身分、位置、幾何及藍色外牆保留。東區新增兩棟，居民動畫由 1,000 增至 1,200 條，原生檔中的全部居民點均有跨幀位移。
- A06 的單機情境確認同分支另一世界更新光照後，原城市計畫仍能提交。另以測試確認兩個世界先後發布後，查詢舊世界回傳的分支版本可直接供新規劃使用。
- 候選人口為零時藍牆覆寫失去目標，建置遭拒。四份歷史產物未變。產物與記錄保存在本機 demo 目錄的 city.blend、report.json 和 scene-check.json。

### 已知限制

目前每個請求選取一個世界或場景，每個工作空間同時建置兩項任務。城市使用固定的範例圖，每區十個建築槽位。增量重用發生在生成資料層，Blender 仍會重新裝配原生場景。每位居民都有動畫頂點，為了控制畫面密度，每棟最多展示六個人偶。手工覆寫由來源定義，尚未擷取外部 GUI 的即時編輯。

## M2　共同編輯與大量場景 · 本機城市範圍已驗收

本階段按三項使用者成果驗收。跨模組責任與版本邊界見 [M2 整合約定](M2_INTERFACES.md)。

| 工作 | 狀態 | 必須保留的成果 |
|---|---|---|
| [P06 共同創作](M2_COLLAB.md) | M2 通過 | A04，真實 Blender GUI 與兩個 CLI 從同版修改相機、樓高和外牆。程式操作 GUI，成功解決衝突、局部撤銷、另存重開及合併取景 |
| [P07 大量場景](M2_BATCH.md) | M2 通過 | A09，兩批各 100 個目標採用真實 SQLite 及受控引擎。每頁 7 項、同時兩槽，模擬一項衝突後獨立發布 99 項，整組發布 0 項。另以真實 Blender 兩個程序建置兩個世界 |
| [P08 共享資產](M2_ASSETS.md) | M2 通過 | A13，兩個世界使用固定及追蹤材質，驗證個別覆寫、跨目錄還原、原生檔顏色及缺件時只阻止相依世界的建置 |

### 整合證據

沿用 M1 的測試命令，含 Blender 的 83 項測試全部通過。四份本機報告位於 `demo/m2` 下的 `collab`、`batch`、`assets` 和 `journey` 子目錄，各自名為 `report.json`。[雙城示範](M2_QUICKSTART.md) 從新工作空間完成跨組流程。重開原生檔核對海港城的局部顏色改動和果園城未變的材質。

### 適用範圍

本版以單機及 M1 城市為主。GUI 同步建築高度、外牆及正交相機比例。其他手工修改需另存。共享外牆以版本綁定，追蹤引用用 asset sync 更新。一般建置保留基礎產物，view capture 可拍攝協作結果，collab export 可另存合併檔。批次清單整份受理，執行依資源預算派送。尚未涵蓋任意網格或節點協作、跨主機派送或 GPU 配額。

首次 GUI 探測時 Blender 在使用者 TEMP 建立 quit.blend，無法確認先前是否已有同名復原檔。隨後已隔離每次工作階段的暫存與偏好設定，確認正式驗收的復原檔留在該工作階段，原始建置檔未變。

## M3　專業操作及擴充 · 本機代表情境已驗收

從 M1、M2 的城市範例擴展到自訂場景。一般場景、工具、模擬器與 Blender 共用[場景提交介面](M3_INTERFACES.md)。

| 工作 | 狀態 | 預期可驗收成果 |
|---|---|---|
| [P09 原生及高階創作](M3_CREATIVE.md) | 代表情境通過 | A01、A03，13 個 CLI 程序建立金桔靜物，讀回桌面與瓶底距離為 0 公尺，其他幾何未變。保存兩個視角、合成圖、GLB 及原生檔 |
| [P10 自訂工具](M3_TOOLS.md) | 代表情境通過 | A10，獨立終端重用道路工具，升級至 1.3.0 後按原鎖 1.2.0 重播及回退。兩區道路各 60 平方公尺，接縫吻合。直接及工作流的未授權網路要求均遭拒 |
| [P11 時間、模擬與觀察](M3_SIMULATION.md) | 代表情境通過 | A08，第 73 幀施加衝量，從第 72 幀狀態續算與完整重跑一致。另比較兩個求解器版本與不同工作程序數 |

### 跨項目交付

以 M1 的實機測試命令執行全套 156 項檢查，全部通過。CLI 新增 49 項操作，共 85 項。實機報告位於本機 demo/m3 目錄，依序為 creative/report.json、tools/provenance/report.json、simulation/verified/report.json 及 showcase/report.json。模擬早期取景曾錯用第一幀，已修復並加入像素回歸檢查。以 verified 子目錄為準，指定第 80 幀後兩版影像有 16,088 個像素不同，兩版動畫共 480 個取樣的最大距離誤差約為 1.23 × 10⁻⁷ 公尺。

[Pulse 動力雕塑](M3_QUICKSTART.md) 由九個 CLI 程序完成空間初始化、場景建立、自訂拱門網格生成、四球物理模擬、動畫寫入及接手查詢。獨立 Blender 程序讀取已提交副本、完成燈光色彩輸出並渲染 96 幀無聲影片。重開作品核對四球共 384 個高度樣本，球心最低高度與鼓面加半徑的差距小於 0.000001 公尺。

### 適用範圍

M3 的一般場景可獨立使用，M2 的 GUI 同步仍限城市。Blender 4.5.18 探測結果有 6,297 個操作器、型別和屬性識別，其中 9 項低階識別有直接驗收證據。可列舉的項目不等於已開放的操作。工具採用有範圍限制的 mesh-v1 網格公式與同步工作流。模擬支援球與水平面的接觸，尚未涵蓋任意物件互撞。[搬移](M3_BUNDLE.md)只包含已發布的場景與明列產物，唯讀取景的臨時結果需要另存。

## M4　引擎自主開發 · Windows 本機 A11 已驗收

P12 採用[兩條獨立驗收路線](M4_INTERFACES.md)。本機官方基線是 Blender 4.5.18 LTS，修訂 4b433dc91dcc。原始引擎與專案維持原狀。

| 工作 | 進度 | 判定方式 |
|---|---|---|
| [來源分支與補丁](M4_SOURCE.md) | 通過 | 展開的 13,712 個來源檔與官方封存檔比對。保留基線，拒絕過期補丁 |
| [原生擴充](M4_QUICKSTART.md) | 通過 | C++ 動態庫在 Blender 副本中執行。由 mesh.road 建立 322 個頂點與 160 個面的道路，重開量測面積約 76.8 平方公尺 |
| [Blender 本體](M4_CORE.md) | 通過 | 自行編譯的 Blender Lite 4.5.18 已內建 GeometryNodeB3DRoad。三車道面積 252 平方公尺，改成四車道後 336 平方公尺，保存重開後可求值 |
| [版本與回退](M4_CHANNELS.md) | 兩條路線均通過 | 候選通過指定驗證後才能啟用。切換及回退期間，官方版的 48 幀與 96 幀渲染各自持續執行，綁定候選的場景仍能編輯 |

操作目錄共 97 項，包含 10 個新增的引擎操作與兩個條件式創作操作。可用 capabilities --scene 查詢該場景實際綁定的建置。engine jobs 列出背景建置、比較和測試，task get 讀取單一結果。取消在安全點生效。

本機採 Visual Studio 2022 14.44、Windows SDK 10.0.26100、CMake 及 Ninja。建置輸入需為可信任來源。分離目錄與程序可保留原件，無法隔離任意惡意建置腳本。建置快取、依賴與完整來源副本會保留在本機，供增量重建使用。

### 驗收紀錄

1. 官方來源完成 4,974 個基準建置步驟。保留 Python 和幾何節點的 Lite 設定未編入 Cycles，色彩管理使用 Standard。不要用這份低最佳化配置推估完整版效能。
2. [刻意錯誤及修正補丁](../examples/engine/core/README.md) 觸發第 88 行 MSVC C1189。失敗期間官方引擎保持可用。修正僅需同步一個檔案，經 158 個增量步驟生成獨立執行檔。未通過 city-node 套件時不能啟用。
3. 本機核心報告位於 demo/m4/core/report.json，實測通過的建置識別以 c4bbaa22 開頭。搭配專屬候選開啟同目錄 road.blend。另一份 demo/m4/extension/report.json 驗證原生 DLL 路線，濱海公路示範位於該目錄的 road.blend。兩個示範工作空間均已回退至原版通道。
4. 全套回歸在開啟 B3D_TEST_BLENDER、B3D_TEST_COMPILER、B3D_TEST_EXTENSION 三個環境開關後執行，197 項通過。首次遇到的日誌鎖定競態已修正，背景程序釋放日誌後才回報終態。後續另以指定場景的能力查詢確認原版及擴充版的操作可用性不同。

## M5　Windows x64 發行與擴展 · 0.5.0

P13 將兩種安裝方式、引擎版本共存與資料搬移放在同一條操作流程驗收。[整合邊界](M5_INTERFACES.md) 說明兩種套件的差異。先讀 [首次啟動](M5_START.md) 或 [安裝管理](M5_INSTALL.md)。

| 項目 | 驗收內容 |
|---|---|
| 獨立發行 | core 外接引擎，full 內含官方 4.5.18 LTS。兩包內建 Python，核對逐檔摘要與可攜入口 |
| 版本與遷移 | 跨版預檢、遷移到新位置、保留原工作空間，缺少自訂節點時先取得明確的烘焙選擇 |
| 操作與恢復 | 內建和外接環境重開同一封裝，驗證 GUI 協作、失聯後重送和原件保護 |

### 收尾驗收

- [工作項目追溯](M5_TRACE.md) 彙整 P01 至 P13 的交付邊界。[雙版本驗收](M5_VERIFICATION.md) 定義如何在開發環境外檢查安裝包。版本 0.5.0 有 104 個可發現的操作，個別操作依引擎及場景而定。
- [世界工具](M5_WORLD_TOOLS.md) 可將已啟用的 mesh-v1 算子加到世界定義。另一終端將道路由 3 公尺改為 6 公尺，重開原生檔驗證面積從 300 到 600 平方公尺，穩定身分、工具版本與原件均保留。
- [A02 及引擎操作](M5_GUI.md) 以隔離桌面的真實 Blender 視窗和 CLI 核對物件變更，未在使用者的視窗模擬鍵盤滑鼠。
- [A07 及 ENG-03](M5_TRACE.md) 確認日照先改成 50° 後，失效的人口計畫會被拒絕，新計畫保留日照及 1,200 人。相機同欄位衝突保留兩份候選。
- [A12 中斷恢復](M5_RECOVERY.md) 以獨立程序分別在發布前、發布後尚未回覆時中斷。重送同一冪等鍵沿用原任務，僅一個有效結果。自動接手限有冪等鍵的單世界建置。
- [版本共存](M5_ENGINES.md) 驗證官方 4.5.17 及 4.5.18 的選擇與回退。外接執行檔若在工作期間更換，發布時會重新確認身分。
- [專案遷移](M5_MIGRATION.md) 測試 M4 原生節點在官方引擎中的不相容情況。明確允許後在副本烘焙，三個面保有 252 平方公尺面積。普通網格不再提供原生節點的參數編輯能力，原版專案保留。

### 環境與範圍

此交付以同一台 Windows x64 主機上的分離目錄、獨立用戶端及兩份引擎驗證。未在第二台實體電腦測試。跨機派送、專用引擎及完整原生能力覆蓋仍是長期目標。這次未向外部服務公開發佈。[來源與元件說明](M5_NOTICES.md) 記錄本機交付物及再散布前的核對範圍。

範圍與依賴見 [開發計畫](ROADMAP.md)。[完整產品驗收矩陣](ACCEPTANCE.md) 含後續功能，不能以 M1 的局部證據判定整體通過。
