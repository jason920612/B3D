# 獨立遊戲引擎預覽驗收

從[燈塔小島](M10_START.md)開始試玩。玩家可離線執行，無須啟動 Blender。由原始碼產生四種獨立產品見[封裝指南](M20_LOCAL.md)。本次使用 Windows x64 開發機與同機 WSL2 Ubuntu x64。以下結果只涵蓋實際執行的路徑，尚未達到[穩定發行條件](M20.md)。

## Jetty　獨立編輯器

需要 AI 從任意目錄建立工作空間、編譯多個世界或分別操作不同實例時，先看[Jetty 入門](M20_JETTY.md)。本機 `dist/B3D-Jetty-aa96688/` 的兩個平台目錄各有一份[壓縮包與清單](M20_JETTY_ARCHIVES.md)。Windows 及 Linux 都從解壓後的 CLI [另開程序讀回](M20_JETTY_PORTABLE.json)兩份世界清單。Linux 只在同機 WSL2 驗收。Jetty 單獨供開發者使用，完整四產品離線包仍採用 Inlet。

## Inlet　c2404663

本機離線包 `dist/B3D-M20-offline-c2404663.zip` 共 47,262,200 位元組。解開後依[玩家指南](INLET_PLAY.md)啟動遊戲，或按[編輯器指南](INLET_CLI.md)執行 `two_worlds.py`。研究原生模組可另行[組裝研究環境](M20_AUTHORING_SETUP.md)。

**從 Estuary 升級時，若要保留進度，請另選新檔名。** Inlet 會拒絕覆寫不同世界或修訂的存檔。新版 `coast` 修訂已變，`gate` 與 `lamp` 仍為同修訂，開新遊戲時可以覆寫原檔。詳見[存檔實測](M20_INLET_SLOTS.md)及[升級與回退](M20_INLET_DELTA.md)。

```powershell
python -B scripts/m20_verify_offline.py dist/B3D-M20-offline-c2404663.zip --sha256 12dfbe4f1277d16cd76863ce313a9c7baab66b56595b01a9ae0f1c12b381514f
```

Windows 與同機 WSL2 的[離線雙向回放](M20_INLET_OFFLINE_REPLAY.json)共比對 5,602 步。兩端均在雨天返回碼頭，獲得一次獎勵。[重建比對](M20_INLET_REBUILD.md)核對了兩輪建置的 2,327 份產品檔。Windows 首輪陰影預檢曾失敗，原檔重試與另一次建置均通過，詳見[未查明原因的紀錄](M20_INLET_BUILD.md)。

[本機驗收](M20_INLET.json)已完成。[八份交接包](M20_FIELD_HANDOFF.md)已在本機[複核](M20_INLET_HANDOFF.json)，尚未送往外機。[發行資格](M20_INLET_READINESS.json)仍缺獨立主機與 Linux 實體 GPU 證據，未正式簽署或對外發行。

## Estuary　870b9c65

本機離線包 `dist/B3D-M20-offline-870b9c65.zip` 共 47,256,724 位元組。解開後可依[玩家指南](ESTUARY_PLAY.md)啟動遊戲，或按[編輯器指南](ESTUARY_CLI.md)執行隨附的 `two_worlds.py`。研究原生模組另見[雙 ZIP 組裝](M20_AUTHORING_SETUP.md)。

**從 Causeway 升級時請另選新存檔路徑。** 此包的同名世界即使修訂不同，仍能用 `--save` 覆寫指定的舊檔。玩家與專服的網路模擬版本也已變動，請同步升級。

```powershell
python -B scripts/m20_verify_offline.py dist/B3D-M20-offline-870b9c65.zip --sha256 a803c5a2b9a36a79df718738bb23e234bad51784085bc5913f17d78e366178ad
```

| 交付項目 | 實測結果 |
|---|---|
| [八包建置](M20_ESTUARY_BUILD.md)與[雙向回放](M20_ESTUARY_OFFLINE_REPLAY.json) | 兩平台從最終 ZIP 交換回放，5,602 步一致，雨中返港且獎勵一次。 |
| [原包編輯器](M20_ESTUARY_EDITOR.md) | 97 個世界全部通過原生驗證。第二批更新 95 個，失敗的兩個維持原清單。 |
| [升級與回退](M20_ESTUARY_DELTA.md) | Windows、Linux 各四個包的差分目標合計分別少傳 70.94%、9.94%。 |
| [資格矩陣](M20_ESTUARY_READINESS.json) | 40 份證據完整，本機 8/8。兩端共用硬體，WSL2 用軟體渲染，硬體圖形 4/6，獨立實機 0/8。正式簽署及散布未核准。 |

## Causeway　b9b07bbf

本機離線包 `dist/B3D-M20-offline-b9b07bbf.zip` 共 47,243,646 位元組。按[玩家指南](CAUSEWAY_PLAY.md)選擇海岸、塔門或路燈，或先看[遊戲畫面](causeway/README.md)。另有[雙 ZIP 研究環境](M20_AUTHORING_SETUP.md)，只玩遊戲無需下載研究來源。

```powershell
python -B scripts/m20_verify_offline.py dist/B3D-M20-offline-b9b07bbf.zip --sha256 033126bd9dc92c6b88e4f21ff2d0ae1f49e123c579a08af7d423b83c90c1cc55
```

| 交付項目 | 本機結果 |
|---|---|
| [離線包雙向回放](M20_CAUSEWAY_OFFLINE_REPLAY.json) | Windows 與 WSL2 交換錄製檔，5,602 步一致。雨中返港，燈塔點亮，獎勵一次。 |
| [更新與回退](M20_CAUSEWAY_DELTA.md) | 從 Headland 更新八包少傳 39.87%。重新啟用新版後三個世界都可續玩。 |
| [移除與離線復原](M20_CAUSEWAY_REMOVE.md) | 兩平台各測兩條升級路線。回退並移除新版後，舊進度與新版另存檔皆保留。另一安裝目錄從共用塊重組，無需重新下載產品。 |
| [兩次建置比對](M20_CAUSEWAY_REBUILD.md) | 2,327 份產品檔逐位元相同。八個壓縮包的計畫識別資料不同，套用首輪計畫後均可重現。 |
| [受邀玩家與多世界](M20_CAUSEWAY_LINK.md) | 同機回環測試涵蓋受限邀請及 65 個世界。 |
| [驗收矩陣](M20_READINESS.md) | 40 份證據齊全，本機 8/8，硬體圖形 4/6。Linux 使用軟體渲染，獨立機 0/8，尚未取得穩定發行資格。 |

## Headland　9a535727

本機離線包 `dist/B3D-M20-offline-9a535727.zip` 共 45,441,731 位元組，含 Windows x64 與 Linux x64 各一套玩家、專服、SDK 和編輯器。核對[摘要](M20_LOCAL.sha256)後按[玩家指南](HEADLAND_PLAY.md)解開所需產品。從 Seawall 升級請同步更換玩家與專服。

```powershell
python -B scripts/m20_verify_offline.py dist/B3D-M20-offline-9a535727.zip --sha256 157402222a0e030fb090640109421cfd12b39cb3580245b6fcb90e91368dbe70
```

| 交付項目 | 已驗證範圍 |
|---|---|
| [最終 ZIP 雙向回放](M20_HEADLAND_OFFLINE_REPLAY.json) | Windows 和 WSL2 各自從封存檔錄製、交換回放。5,602 步一致，雨天返港，燈塔點亮，獎勵一次。 |
| [地圖與車內存檔](M20_HEADLAND_DRIVE.md) | 以舊版第 1,400 步存檔檢查新街區，回放 120 步後的車速、方向與位置一致。 |
| [升級與回退](M20_HEADLAND_DELTA.md) | 八包在本機更新測試中少傳輸 18,969,676 位元組。 |
| [重建與發行檢查](M20_HEADLAND_REBUILD.md) | 兩份建置的 2,317 個產品檔相同。缺授權、產品變更和缺 Linux SDK 驗收證據均會阻擋切換。 |
| [離線工具演練](M20_FIELD_HEADLAND.md) | 四產品共核對 210 份原始證據。兩端共用同一主機，八格均無獨立資格。 |
| [實機矩陣](M20_HEADLAND_READINESS.json) | 本機 8/8，硬體繪圖 4/6，獨立電腦 0/8。Linux Vulkan 仍為軟體繪圖。 |

另有[同版 AI 研究套件](M20_AUTHORING_SETUP.md)、[多世界控制器](M20_FLEET_PORTABLE.md)及[離線驗收工具](M20_FIELD_GUIDE.md)。控制器在 `dist/B3D-M20-fleet-9a535727/`，需搭配原封專服。這批預覽包取自[固定快照](M20_HEADLAND_SOURCE.json)，不包含[主分支後續開發](../PROGRESS.md)。

## Seawall　489a94d4

本機交付檔 `dist/B3D-M20-offline-489a94d4.zip` 共 38,962,090 位元組。先核對[交付摘要](M20_LOCAL.sha256)，完整解開後依[玩家指南](SEAWALL_PLAY.md)選擇產品。開發者另有[同版研究套件](M20_AUTHORING_SETUP.md)。玩家與專服請一起從 Harborlight 更新，新版已修正另一位玩家重試時清除駕駛權的問題。

```powershell
python -B scripts/m20_verify_offline.py dist/B3D-M20-offline-489a94d4.zip --sha256 0874f6c3edbeaca99827cbae2599a00b89147bb3da327a26a688f1293567f9b4
```

[本機八包驗收](M20_SEAWALL.json)及[升降版](M20_SEAWALL_UPDATE.md)已完成。[最終 ZIP 雙向回放](M20_SEAWALL_OFFLINE_REPLAY.json)比對 5,602 步狀態摘要，均相同且獎勵一次。[兩次建置](M20_SEAWALL_REBUILD.md)有 2,315 個產品檔逐位元相同，原始壓縮檔的計畫識別資料不同。[硬體驗收](M20_SEAWALL_READINESS.json)仍缺獨立實機與 Linux 硬體 Vulkan。後續 M5 海島整合、即時串流與差分更新尚未納入這份 ZIP。

## 開發分支的合併驗收

[碰撞、駕駛權及光照共用工作目錄](M11_COMBINED.md)記錄的是 Harborlight 封裝後的開發版。兩位玩家同時爭座後，由另一組請求執行三球碰撞、增能拒絕、斜軸掃掠及光學測量。專服檢查點維持相同，步行者重試未改變駕駛權和車速。Windows 全模組組態與獨立專服的驗收分開計算。網路模擬摘要改變，須同步更新客戶端及專服。

## M6 至 M17 逐項核對

下表連到 72 項驗收條件的證據和缺口。核對基準為 Foundry 建置開始時的開發紀錄，各份量測保留當時的版本範圍。表中的 `.runtime/` 和 `demo/` 是本機資料，公開倉庫提供對應的程式、說明及部分摘要。

| 範圍 | 核對項目 |
|---|---|
| [M6、M7、M8、M10](AUDIT_RUNTIME.md) | 多世界執行、渲染、資產交換及試玩 |
| [M9、M11、M16、M17](AUDIT_PHYSICS.md) | 碰撞、光學、進階渲染及物理求解 |
| [M12 至 M15](AUDIT_WORLD.md) | 世界生成、動畫、NPC 與連線 |

## 收到離線 ZIP 後

先從獨立可信來源取得該版 ZIP 的 SHA-256，再用 Python 3 執行[離線核對工具](../../scripts/m20_verify_offline.py)。工具不解壓或執行封裝內的程式。它會比對整包、內部清單、八個產品、驗收摘要和主機檢查指令。以下範例使用 Harborlight 的[本機交付摘要](M20_LOCAL.sha256)。

```powershell
python -B scripts/m20_verify_offline.py dist/B3D-M20-offline-6206af89.zip --sha256 57e6952f572776cb1ed8a018ec0b099b3e29e3655a221537770a93ad02cfb8c4
```

核對不符時請停止安裝。這項工具已核對三版歷史離線包，並拒絕不符的外部摘要、被換掉的指南和未列入清單的檔案。這項檢查不會授予正式簽署或發行資格。

### 驗收前記錄主機環境

建立新離線包時可為 `scripts/m20_offline_kit.py` 加上 `--machine`。此選項另附 Windows PowerShell 和 Linux Bash [量測工具](M20_MACHINE.md)，以及使用該版本索引與摘要的操作範例。收到檔案後先以 `scripts/m20_verify_offline.py` 檢查，輸出的 `machine_tools` 表示是否隨附。外層 ZIP 完整解開後，依 `docs/game/M20_MACHINE.md` 記錄要執行測試的系統，再按 `M20_HOST.md` 啟動產品。

已從 Foundry 建立獨立測試用副本，驗證 19 個成員並在 Windows 與 WSL2 執行其中的量測腳本。原交付 ZIP 保留原始內容，共 16 個成員另加 `SHA256SUMS`，不含額外的量測工具。此機的 WSL2 經 Vulkan 列舉僅有 llvmpipe CPU 裝置。即使 OpenGL 可透過 D3D12 使用 RTX 4060，仍無法據此確認 Linux 的硬體 Vulkan 路線。

## 本機交付版本

### Harborlight　6206af89

[最終離線 ZIP 雙向回放](M20_OFFLINE_REPLAY.md)已在 Windows 和同機 WSL2 通過。兩端各自錄製雨天碼頭任務並重播對方的原始追蹤，5,602 步狀態摘要一致。

本機離線包 `dist/B3D-M20-offline-6206af89.zip` 共 38,751,511 位元組，附兩平台的[主機環境量測](M20_MACHINE.md)。另有 585,401 位元組的研究套件 `dist/B3D-M19-authoring-6206af89.zip`。遊玩請直接依[港口任務指南](HARBORLIGHT_PLAY.md)操作。需要編譯研究候選時，依[兩個 ZIP 的組裝方法](M20_AUTHORING_SETUP.md)建立新目錄。

- 從最終離線包解出 Windows 玩家，完成 5,602 步並領取一次獎勵。兩平台[互換駕車存檔](M20_HARBORLIGHT_PROFILE.md)後亦能完成任務。由 Foundry [升級與回退](M20_HARBORLIGHT_UPDATE.md)可以保留前後兩份進度。
- [交付報告](M20_HARBORLIGHT.json)包含八包及 38 份證據。[跨目錄重編](M20_HARBORLIGHT_REBUILD.md)的 2,315 個產品檔逐位元一致。原始壓縮包的計畫識別資料不同，統一計畫編號後八包可重現。
- [原包光照探針](M16_PROBES.md)、[編輯器三入口回歸](M18_HARBORLIGHT.md)和[路燈畫面](M20_EDITOR_LAMP.md)已有實測。[驗收矩陣](M20_HARBORLIGHT_READINESS.json)保留兩條 Linux 硬體路線、獨立機器、簽署及外部發行資格的缺口。
- 已知限制是非駕駛玩家重試時可能重設隊友的車速和駕駛權。請先避免此操作。[駕駛權修正](M10_SEAT.md)與後續碰撞及照明調整未納入本版。

### Foundry　72725643

本機離線檔 `dist/B3D-M20-offline-72725643.zip` 共 38,153,401 位元組。解開後先看 [PLAY.md](FOUNDRY_PLAY.md)，再從 `dist/B3D-M20-preview-72725643/` 解開所選平台和產品。遊玩不需要 Blender。AI 若要重編原生研究候選，另取 `dist/B3D-M19-authoring-72725643.zip`，可[直接用兩個 ZIP 組裝](M20_AUTHORING_SETUP.md)，也可依[研究套件指南](M19_AUTHORING.md)只取同版編輯器及索引。

- [交付驗收](M20_QA.md)覆蓋八包、38 份證據與 2,555 個解壓成員。從最終 ZIP 解出的 Windows 玩家另跑雨天碼頭，於第 5,602 步完成，獎勵一次，終態摘要 `4366004e7d9cce28f71592e46f8702d16538dda76f0c626aeeae85d6ed72722d`。
- Windows 和 Linux 的[駕車存檔可以互換](M20_DOCK_PROFILE.md)。[前版升級及離線回退](M20_FOUNDRY_UPDATE.md)保留兩份進度。連線模擬摘要已變，客戶端與專服請一起更新。
- [第二次從來源重編](M20_FOUNDRY_REBUILD.md)有 10 個 Windows 產品檔位置不同。兩個系統仍共用開發機。沒有取得正式簽署或外部發行資格。
- 這份包保留原始候選。後續的[光照探針](M16_PROBES.md)、[多世界編輯修正](M18_MATRIX.md)及[可攜建置路徑](M20_PORTABLE_BUILD.md)已進入開發分支，未納入本包。

### Breakwater　0816f1cf

本版離線檔為 `dist/B3D-M20-offline-0816f1cf.zip`，共 38,079,766 位元組。先打開外層的 `PLAY.md`，從 `dist/B3D-M20-preview-0816f1cf/` 另行完整解開所選產品。Windows 玩家使用 `.\b3d-player.exe --dock --dock-view split` 進入雨天碼頭。Linux 使用 `./b3d-player --dock --dock-view split`。

同層另有 `dist/B3D-M20-breakwater-0816f1cf.mp4`。這份無聲回放保留第 1 步至第 5,602 步的 1,402 張遊戲畫面，依模擬時刻編排成約 93 秒的影片。播放幀率不代表即時渲染速度。已由最終 ZIP 解出 Windows 玩家並依照指南重跑，終態與[碼頭原始紀錄](M17_BREAKWATER.json)一致。

從已驗證的本機產物建立另一份副本時使用下列命令。工具拒絕覆寫原檔。

```powershell
python -B scripts/m20_offline_kit.py --summary docs/game/M20_BREAKWATER.json --guide docs/game/BREAKWATER_PLAY.md --destination .runtime/m20/breakwater-copy
```

先讀[玩家操作與自動回放](BREAKWATER_PLAY.md)。本版[重新建置兩平台的原生產品](M20_BREAKWATER_BUILD.md)，與 Tide 的模擬摘要不同。請成組替換客戶端與專服。舊玩家進度可用[本機 HTTPS 升級流程](M20_BREAKWATER_UPDATE.md)續玩，直接解壓遊玩則不需要更新器。

| 想驗證的行為 | 對應操作與證據 |
|---|---|
| 雨中走過木柵、帆布和浮標再返回港口 | [碼頭玩家](M17_PLAYER.md)可由鍵鼠操作，或用內建規則玩家記錄輸入，再以兩個視角重播。 |
| 碎片分離後再碰撞、護舷偏載、水柱反作用力 | [編輯器獨立求解案例](M17_PACKAGE.md)提供明確配置。這三種模型是分開驗證的選項，並非碼頭支線預設全部採用。 |
| 比對動畫掛點和變形位置 | [兩個圖形後端](M13_SKIN_RENDER.md)實際繪製相同的角色片段。Linux 編輯器另以 CPU 核對。 |
| 讓移動中的遮片投下日光陰影 | Windows 編輯器的[骨架陰影](M16_SKIN_DXR.md)用當幀的變形幾何追蹤射線。Windows 玩家另有[場景日光](M16_PLAYER_DXR.md)。 |

### Tide　d3ff537e

Tide 離線檔為 `dist/B3D-M20-offline-d3ff537e.zip`，共 35,984,486 位元組。解開後進入 `dist/B3D-M20-preview-d3ff537e/`。Windows 請再解壓 `b3d-player-windows-x64.zip` 並執行 `b3d-player.exe`。Linux 請用 `tar -xzf b3d-player-linux-x64.tar.gz` 保留可執行權限，再從玩家目錄執行 `./b3d-player`。遊玩不需網路或 Blender。重封時使用[本版驗收摘要](M20_TIDE.json)。

```powershell
python -B scripts/m20_offline_kit.py --summary docs/game/M20_TIDE.json --destination .runtime/m20/tide-copy
```

[本次八包](M20_TIDE.md)使用同一組世界與網路契約。Windows 和 Linux 的玩家、專服、SDK、編輯器各自解開後使用。玩家和專服應一起升級。與 `17b4d51a` 相比，模擬摘要已改變，不能直接接管舊版連線。單機玩家則可[保留舊存檔繼續遊玩](M20_TIDE_UPDATE.md)。

要試[硬體日照陰影](M16_PLAYER_DXR.md)，請在 Windows 解開玩家 ZIP，從該玩家目錄啟動。無相容硬體時使用 `auto` 可降級，要求一定啟用時選 `dxr`。直接開啟玩家預設關閉。

```powershell
.\b3d-player.exe --backend d3d12 --sun-shadows auto
```

兩平台的編輯器均可用 [M19 試玩套件](M19_MATRIX.md)執行兩世界各三種子的路線。這六個配置會改變天氣及門的位置。跨平台位置軌跡摘要逐組相同，返港時間依次為第 5,200、5,209、5,206、5,263、5,257、5,270 步。

Windows 的[整城模擬](M14_INTEGRATION.md)與[連線專服](M15_LATENCY.md)可分別在啟動程序前設定 `B3D_CITY_TICK_BOOST=1` 和 `B3D_NET_TICK_BOOST=1`。兩個選項預設關閉。下表的時序是啟用後各自獨立量測的結果，沒有把兩項負載同時施加到主機。兩項都按 60 Hz 執行，每輪從新程序開始，先暖機 1,800 步再記錄 7,200 步，包含當步開始前的延遲。

### 交付檔案核對

[交付檔案的核對清單](M20_LOCAL.sha256)包含三版離線套件、碼頭回放影片、兩平台更新器與[專服交接工具](M20_HANDOVER_PORTABLE.md)。在專案根目錄可用下列命令一次核對。此清單供比對本機檔案，沒有附正式發行簽章。

```powershell
Get-Content docs/game/M20_LOCAL.sha256 | ForEach-Object {
    $expected, $name = $_ -split '  ', 2
    $actual = (Get-FileHash -LiteralPath (Join-Path dist $name) -Algorithm SHA256 -ErrorAction Stop).Hash
    if ($actual -ne $expected) { throw "檔案摘要不符 $name" }
    Write-Output "通過 $name"
}
```

另有[可攜更新器](M20_UPDATE.md)可搭配受信任的測試倉庫使用。Windows ZIP 及 Linux tar.gz 放在 `dist/B3D-M20-updater-17b4d51a/`，兩者均附依賴與授權檔。離線試玩無須安裝更新器。

### Beacon　17b4d51a

管理多個安裝位置時可重用[同版下載區塊](M20_SHARED.md)。從 `67d3b968` 升級至 Beacon 時，兩平台的玩家和編輯器都需要[完整下載](M20_COST.md)。這兩版的專服模擬規則不同，不能直接移交執行中的場次，詳見[專服交接](M20_HANDOVER.md)。

單一離線檔 `dist/B3D-M20-offline-17b4d51a.zip` 共 35,831,459 位元組，SHA-256 為 `432a857eade8dbf5c8b83f3c681801c7e3d608bf794456a132096df893522134`。解開後進入 `dist/B3D-M20-preview-17b4d51a/`，再完整解壓所需產品。Windows 直接開啟玩家目錄的 `b3d-player.exe`。封裝另附[離線主機工具](M20_HOST.md)。從同一批驗收資料與本機預覽目錄產生副本時可執行 `python scripts/m20_offline_kit.py --destination .runtime/m20/transfer`。

候選 `17b4d51a` 的八個封裝、索引與 `SHA256SUMS` 位於 `dist/B3D-M20-preview-17b4d51a/`。前版 `67d3b968` 供回退。本機產物不隨原始碼發送。兩平台從解壓後的編輯器將門沿 X 軸移動一公尺，開門由第 2,530 步改為第 2,543 步，兩局均完成。詳見[封裝驗收](M20_EVIDENCE.md)。

Windows 宿主 `34020E9C` 通過 30 項 CTest 和下列整合旅程。加入路燈後、調整城市計時前的 Windows 宿主 `615CE582` 的 Vulkan 與 D3D12 都通過開啟除錯層的 A01–A05，2,690 份畫面平面摘要與原基準一致。

### 從 Beacon 延伸的驗收

下列功能獨立驗收，尚未整合進 `17b4d51a` 的八個產品包。

- [玩家即時日照](M16_PLAYER_DXR.md)可在 Windows 測試版用 `--backend d3d12 --sun-shadows dxr` 開啟。預設關閉。RTX 4060 上比對了 21,682 個像素和 16 幀權威狀態。
- [跨世界試玩](M19_MATRIX.md)以兩世界各三個種子產生六條不同軌跡，每組比較基準、固定輸入與規則玩家閉環。六組共 18 局，通過行為比較仍須符合其餘採用條件。
- [專服雙向交接](M20_HANDOVER_COMPAT.md)使用原封控制器，從 `17b4d51a` 切到加入檢查點診斷的 `125641f8` 再切回。兩平台均保留新進度，執行檔不同而六欄連線契約一致。

### Beacon 已整合的功能

以下使用 `17b4d51a` 的原封產品驗證。編輯器可外接 Blender，玩家與專服皆不需要 Blender。

- [材質烘焙](M11_BAKE.md)可從 Blender 副本產生六個通道。兩端原封編輯器實測基色及粗糙度，六通道測試在開發環境執行。驗證限單一材質槽、可分離的 Principled BSDF 與不重疊 UV。
- [DXR 1.1 射線](M16_DXR.md)在 RTX 4060 上實際遍歷 62 條射線。這是選配查詢，玩家畫面沒有切換到硬體光追。
- [安裝器復原](M20_FAULT.md)修正取消登錄後、刪除前中斷造成的殘留。兩平台故障案例共驗證 134 次安裝命令與 24 次玩家啟動。缺舊版所有權紀錄或已部分刪除時，會保留剩餘內容供人工確認。遇到無法確認歸屬的未登錄目錄時也不會自動刪除。

## 重現跨模組旅程

在 Windows 原始碼根目錄準備好[建置環境](M06_START.md)及[渲染工具](M07_RESULTS.md)後執行以下命令。

```powershell
./scripts/build_game.ps1 -Jobs 4
python scripts/check_game_integration.py
```

此檢查啟動兩個獨立世界，用 Vulkan 和 D3D12 觀察遊戲狀態，再從存檔建立分支，檢查推進後的隔離。報告包含可執行檔 SHA-256、實例、快照及實際畫面路徑，存於 `.runtime/game/journey-*/report.json`。允許的材質降級詳見腳本。這項檢查與玩家包的任務回放分開執行。

## 已執行範圍與缺口

每列連結至各階段的操作或驗收紀錄。完整案例編號和門檻仍以[開發規格](README.md)為準。

| 階段 | 實測範圍 | 待驗或限制 |
|---|---|---|
| [M7 渲染](M07_RESULTS.md) | A01–05 兩後端除錯層零驗證錯誤，65,536 像素色彩及 ID 相同 | A06 開發機首批六輪僅一輪達標，仍需 G1 |
| [M8 資產](M08_RESULTS.md) | Blender 編輯、資產編譯與單一實例替換 | 乾淨系統重現 |
| [M9 物理](M09_RESULTS.md) | 旋轉門、薄牆、乾濕路煞停及雙實例回放 | 非球體動態旋轉限 Z 軸 |
| [M10 玩家](M10_START.md) | Windows 與 Linux 皆於 5,207 步完成任務，獎勵一次，摘要相同 | 實體控制器及音訊拔插，Linux 僅用 llvmpipe 驗證 Vulkan |
| [M11 光照](M11_START.md) | CPU 材質、陰影與反鋸齒參照，另測 D3D12 分群光照及[Blender 六通道烘焙](M11_BAKE.md) | GPU 完整路徑及 G1 效能 |
| [M12 程序世界](M12_START.md) | 4,096 格與 8,064 共享邊，[單宿主與八宿主](M12_PROCESSES.md)和原本單執行緒、八執行緒結果一致，5,233 步任務四次跨格皆就緒 | G1 雙視窗負載 |
| [M13 動畫](M13_RESULTS.md) | 時間軸及 [Windows Vulkan、D3D12 蒙皮](M13_SKIN_RENDER.md)，頂點誤差小於 0.001 mm | Linux 圖形端與完整玩家連續動畫 |
| [M14 NPC](M14_RESULTS.md) | 40 人過橋、千人分級及回滾。[整城六輪](M14_TIDE_TIMING.json)每城一萬人，整步 p99 單城 6.26–7.20 ms，四城 15.22–16.04 ms | 專用量測程式，未納入連線和渲染，仍需 S1 整城 |
| [M15 連線](M15_RESULTS.md) | Tide 四組配對、[雙世界長測](M15_TIDE_TIMING.json) 27,000 步。16 個客戶端提交 432,000 筆輸入，完整接收 144,000 份快照 | [選配排程](M15_LATENCY.md)啟用後同機三輪 p99 為 9.35、7.69、7.10 ms。仍需 S1 異機 |
| [M16 進階渲染](M16_START.md) | CPU 光學參照、[玩家日光硬陰影](M16_PLAYER_DXR.md)與[骨架動態投影](M16_SKIN_DXR.md) | 多角色互投陰影、串流分區、其他光源及 G2 |
| [M17 進階物理](M17_RESULTS.md) | [碎片再碰撞](M17_DEBRIS.md)、[四面體護舷](M17_FENDER.md)、[雙向導引浮體](M17_COUPLING.md)與[玩家實拍](M17_PLAYER.md) | 任意網格斷裂、通用三維液體、替代求解器與硬體預算 |
| [M18 編輯器](M18_START.md) | [路燈修改和讀回](M18_LAMP.md)、[升降門回寫與離屏讀回](M18_WRITEBACK.md)、[18 面板全目錄](M18_MATRIX.md)比對桌面、Blender 與 CLI 共 244 種配對 | 修正版待新封裝及乾淨機器複驗 |
| [M19 AI 工具](M19_START.md) | 完整無視窗宿主隔離重建，[兩世界三種子](M19_MATRIX.md)逐步核對、[65 世界分頁與跨終端續跑](M19_SCALE.md) | [Windows 記憶體候選](M19_FULL.md)已通過私人預覽與回退。[Linux 完整宿主](M19_LINUX.md)仍屬探索驗證 |
| [M20 發行](M20_EVIDENCE.md) | 兩平台各四種封裝，[離線主機流程](M20_HOST.md)、存檔、更新、回退與[中斷復原](M20_FAULT.md) | 跨格式已驗，未完成乾淨機器、簽署及穩定通道驗收 |

[量測規格](VALIDATION.md)定義 G1、G2 和 S1。開發機與 WSL 共用硬體，無法獨立證明各測試機的效能或相容性。
