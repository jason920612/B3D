# M20 本機八包驗收

## Causeway 建置來源

[三世界候選](M20_CAUSEWAY_BUILD.md)採用提交 `cce8f66`。同一份[525 項輸入清單](M20_CAUSEWAY_SOURCE.json)已核對 Git 封存、工作樹和建置快照，三者相符。核對其他檢出目錄時，從含核對工具和清單的倉庫執行下列命令，並在末尾附上該目錄。這一步僅確認來源，不能證明封裝合格。

```powershell
git worktree add --detach ../b3d-causeway-source cce8f66b5028e447e97b3dc8408c348263bcb58b
python -B scripts/m20_verify_source.py causeway ../b3d-causeway-source
```

[三個入口](M20_CAUSEWAY_WORLDS.md)採用獨立的通道歷史。沿用舊存檔的測試與發行通道回退分開判定。新版的[玩家邀請](M15_PLAYER_LINK.md)只在管理者核發後啟用。實機驗收還須核對[四組跨機配對](M20_FIELD_NETWORK.md)與[編輯器視窗和串流](M20_FIELD_EDITOR.md)。開發機的 Windows 和 WSL2 演練不具獨立資格。

[完整本機驗收](M20_CAUSEWAY.json)與[編輯器路燈測量](M20_CAUSEWAY_EDITOR_LAMP.md)收錄於[資格矩陣](M20_CAUSEWAY_READINESS.json)。另見[最終 ZIP 雙向回放](M20_CAUSEWAY_OFFLINE_REPLAY.json)和[研究宿主跨平台差異](M19_MODULE_HOST_CAUSEWAY.md)。回放一致只適用於已測路線。

## 封裝、切換與移除

| 驗收 | 適用版本與限制 |
|---|---|
| [A05 雙目錄重建](M20_CAUSEWAY_REBUILD.md) | Causeway 兩輪的產品檔均相同。凍結版本的世界編譯仍依賴原本的暫存位置。後續主分支另通過[可攜世界平行重建](M20_PARALLEL_WORLDS.md)。 |
| [A06 兩程序切換](M20_PREVIEW_RACE.md) | 以相同世界清單的 Harborlight 與 Headland 在隔離預覽通道競爭，Seawall 舊場次保持連線。三世界的 Causeway 另有通道歷史。此測試未操作正式通道。 |
| [A08 移除與復原](M20_CAUSEWAY_REMOVE.md) | 兩條升級路線各自另存新版進度，回退後移除指定版本，核對共用塊與未移除的安裝目錄。 |

## Headland 建置來源

[Headland 研究套件](M19_AUTHORING_HEADLAND.json)含 193 份來源。兩平台均從研究樹重編宿主、專服與客戶端。原封和研究重編組態各自以玩家及觀眾收取三步推送並重新同步，組態之間的模擬摘要不同。17 份網路檔案可讀，這版套件拒絕寫入。[三座島的獨立訂閱](M20_EDITOR_WORLDS.md)另以原包編輯器驗證，舊版專服則經過[不相容場次交接測試](M20_SESSION_LOCK.md)。

[雙平台封裝前檢查](M20_HEADLAND_PREFLIGHT.json)已核對兩端燈塔任務、車輛駕駛權、旋轉掃掠、能量收支及光照校正。兩端任務終態摘要皆為 `50d575e9…`，非駕駛玩家重試時保留原駕駛。網路模擬摘要從 Seawall 的 `f7b6b483…` 變為 `eeadc21d…`，玩家與專服須成組升級。存檔和重播格式名稱均未變，[跨版升級與回退](M20_HEADLAND_UPDATE.md)已驗證駕駛座存檔。[原包回放](M20_HEADLAND_PROFILE.md)在兩平台完成 5,602 步。另見[八包差分驗收](M20_HEADLAND_DELTA.md)與[獨立多世界管理工具](M20_FLEET_BUILD.md)。

[511 份輸入](M20_HEADLAND_SOURCE.json)與 Git 版本 `ff0ae3c` 逐檔比對一致。本輪快照包含 M5 地圖原件與編譯器、內嵌海島、即時網路模組和選配液槽。以下指令檢查建置來源，另從快照重建地圖，以確認內嵌版本符合六份原件。成品須另行驗收。

```powershell
python -B scripts/m20_verify_source.py headland .runtime/m20/headland-build/source
python -I -B .runtime/m20/headland-build/source/scripts/build_m10_island.py --check
```

## Seawall 建置來源

封裝版 `489a94d4` 已完成[雙平台更新與回退](M20_SEAWALL_UPDATE.md)，也已量測[八個產品包的重組成本](M20_COST_SEAWALL.md)。[同版研究套件](M19_AUTHORING_SEAWALL.json)包含 175 份來源，可用[本機摘要](M20_LOCAL.sha256)核對。兩平台均從獨立目錄實編記憶體模組的基準與候選，並以另一個程序讀回結果。物理旋轉參數與光學後端僅檢查命令宣告。

[雙平台封裝前檢查](M20_SEAWALL_PREFLIGHT.json)已通過。Windows 與 Linux 的三體碰撞總動能均為 7 J，非駕駛玩家重試保留駕駛權，單人燈塔任務的最終摘要一致。模擬摘要從 `fb8615d3` 變為 `f7b6b483`，客戶端及專服須成組更新。這份檢查不包含成品升降版或獨立主機驗收。

[Seawall 清單](M20_SEAWALL_SOURCE.json)的 499 份輸入已逐檔核對 Git 版本 `60a5a77`。這份清單涵蓋碰撞、駕駛權與光照修正。從含有核對工具的目錄執行下列命令，將最後一個參數換成待驗證的檢出目錄。來源一致只確認建置輸入，封裝與跨平台連線須另行驗收。

```powershell
python -B scripts/m20_verify_source.py seawall .runtime/m20/seawall-build/source
```

## Harborlight 6206af89

[八包整合](M20_HARBORLIGHT_BUILD.md)及[交付驗收](M20_QA.md)均通過本機檢查。雙平台共用一台開發機。[驗收矩陣](M20_HARBORLIGHT_READINESS.json)將編輯器和玩家的圖形能力分開核對。Windows 的四條路線使用 RTX 4060，WSL2 的兩條路線僅有軟體 Vulkan 證據。獨立實機仍為 0/8。[三項缺陷](M20_HARBORLIGHT_CHANNEL_FAULTS.json)均阻止採用，未更動通道歷史。

### Harborlight 來源核對

[建置來源](M20_HARBORLIGHT_SOURCE.json)共 494 檔，已逐一核對 Git 版本 `ef19292` 的檔案內容。使用[核對工具](../../scripts/m20_verify_source.py)時，請從包含工具與清單的目錄執行。可在命令末尾加上另一份檢出目錄或快照中 `source` 目錄的路徑。核對失敗會列出缺少、改動和多出的檔案，結束碼為非零。

```powershell
python -B scripts/m20_verify_source.py harborlight
python -B scripts/m20_verify_source.py foundry .runtime/m20/foundry-build/source
```

兩份來源各用自己的清單核對皆相符。將 Harborlight 對照 Foundry 時，工具列出了全部八個改動檔案，涵蓋光照探針、編輯器和 Windows 可攜編譯設定。這項檢查不包括建置工具及正式產品驗收。

## Foundry 72725643

[Windows 與 Linux 的八個產品](M20_FOUNDRY_BUILD.md)共用索引 SHA-256 `80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b`。平台為 Windows x64 和同一台電腦的 WSL2 Ubuntu x64。使用[本版遊玩指南](FOUNDRY_PLAY.md)時，請成組更換專服與客戶端。

| 測試 | 這次觀察 |
|---|---|
| A01 [碼頭與跨平台存檔](M20_DOCK_PROFILE.md) | 第 2,800 步在車上存檔。兩平台交叉讀回，加上隔離目錄和最小 Linux 檔案系統共七次，皆於第 5,602 步返港，只發放一次獎勵。存檔的實例識別碼與髮束座標尾數有差異，任務及物理摘要相同。 |
| A02、A03 [整合報告](M20_FOUNDRY_INTEGRATION.json) | 四種客戶端及專服配對、兩端 SDK 測試和六組世界種子軌跡通過。 |
| A04 [研究套件](M19_AUTHORING.md) | 從兩平台編輯器組裝研究環境，拒絕未授權修改建置，取得授權後分別重編記憶體核心基準及候選。完整圖形操作需另驗。 |
| A07、A08 [升級和回退](M20_FOUNDRY_UPDATE.md) | 用前版安裝器升級與離線回退，兩平台各 20 筆操作，共十次續玩均在第 5,207 步返港。兩版存檔格式相同。 |

### 哪些圖形路線已使用硬體

[本機驗收矩陣](M20_READINESS.md)區分工作流、硬體路線及實機資格。Foundry 在[補驗路燈](M20_EDITOR_LAMP.md)之後，六條圖形路線中有四條已使用 RTX 4060。Windows 的玩家和編輯器試玩各自驗過 D3D12 和 Vulkan。Linux 玩家和編輯器試玩皆使用 llvmpipe，兩條硬體路線仍有缺口。此數字不含 Tk 視口的實體顯示時序。八項本機工作流都通過，獨立乾淨機器仍為零項，詳見[逐格結果](M20_FOUNDRY_READINESS_GPU.json)。

### 不使用前版的完整建置

以同批來源的兩份新檢出，Windows 與 Linux 各自完成四項產品，合併版 `80311a72` 另行通過兩端重播、存讀、編輯器範例及 SDK 模組驗證。詳見[空白工作區建置方式](M20_BOOTSTRAP.md)與[結果](M20_BOOTSTRAP.json)。這輪不依賴前一版包，仍使用本機開發工具。後續 Windows 可攜路徑修正未納入這輪試驗。

### Foundry 來源核對

在 [Foundry 來源版本](https://github.com/jason920612/B3D/tree/ffc46f199ea65c8b55907d133e7d9a7bad23fbb6) 的根目錄執行 `python -B scripts/m20_foundry_source.py`，可對照[建置快照](M20_FOUNDRY_SOURCE.json)確認這次候選使用的 494 份檔案。檢查另一份檢出時，在命令末尾附上該目錄。工具列出缺檔、內容不同，以及 `game/`、`b3d/` 內多出的來源，任一項不符即以非零狀態結束。只驗證此版本，不驗證日後的開發分支。

快照 SHA-256 為 `28fc64e27e219515f650576d23ee32f4e17dc16fdac8fbd572b66c03f4aa6c7b`。已用 Git 索引在啟用 `core.autocrlf=true` 的獨立目錄檢出，逐檔一致。另在該副本中刪除、改動及新增各一檔，三者均可辨識。換行轉換會改變輸入摘要，因此倉庫透過 `.gitattributes` 保留這些檔案的原始位元組。此核對只涵蓋[建置流程](M20_FOUNDRY_BUILD.md)的來源，工具鏈、前版包及輸出另驗。

## 本機交付 0816f1cf

Breakwater 的核對基準是 `.runtime/m20/breakwater/packages/index.json`，SHA-256 為 `7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879`。建置、交付及各功能驗收分開保存，避免用前一版效能成績代表本版。Windows 及 WSL2 Ubuntu 使用同一台電腦。

| 證據 | 本次範圍 |
|---|---|
| [建置與重封](M20_BREAKWATER_BUILD.md) · [摘要](M20_BREAKWATER_INTEGRATION.json) | 兩平台各四包、兩端原生安裝器及 SDK、雙城、四組連線、兩世界各三種子、八包獨立重封。 |
| [可重跑的交付檢查](M20_QA.md) · [驗收摘要](M20_BREAKWATER.json) | 離線主機、安裝復原、原生程序追蹤、路燈、移門、Blender 烘焙、圖形任務及存讀檔。 |
| [跨版本升級](M20_BREAKWATER_UPDATE.md) | 使用 Tide 的可信安裝器與舊版可攜更新器。三種失敗保留玩家檔案及進度，兩平台各在每次失敗及最後成功後離線續玩。 |
| [碼頭實拍與重播](M17_PLAYER.md) · [摘要](M17_BREAKWATER.json) | Windows D3D12 和 WSL 軟體繪圖各跑 5,602 步。支線六個階段和最終狀態一致。WSL Vulkan 僅跑開場 120 步。 |
| [編輯器物理](M17_PACKAGE.md) · [摘要](M17_PACKAGE.json) | A01–A08 的獨立求解案例、三個選配模型，兩端各另跑 27 次包內程序。audit 與 cpu 使用相同數值核心。 |
| [骨架變形](M13_SKIN_RENDER.md) · [陰影](M16_SKIN_DXR.md) | Windows 兩個圖形後端及 Linux CPU 姿勢取樣，另以 Windows DXR 驗證移動遮片投影。 |

授權、乾淨機器、指定效能機和異機連線仍需獨立確認。測試倉庫的短期金鑰不供正式更新。

要驗收另一個候選，請參閱[雙平台交付驗收入口](M20_QA.md)。各次驗收都保留自己的候選識別碼、工具與原始報告。

## 本機交付 d3ff537e

[Tide 建置紀錄](M20_TIDE.md)與[整合摘要](M20_TIDE_INTEGRATION.json)涵蓋新建置及重封。正式原生工具與產品包的[本機驗收摘要](M20_TIDE.json)記錄八份封裝及 38 份證據的摘要。原始資料位於 `.runtime/m20/tide/`，索引 SHA-256 為 `c43d1da04fef8a678476fc35eb9b67efb9ffa805f0707160346fb0c47e4e8b9a`。兩平台分別是 Windows 開發機及同機 WSL2 Ubuntu。無外部發行簽章。

- Windows D3D12、Vulkan 和 WSL2 軟體 Vulkan 各自重開及返港，均在第 5,207 步完成。Windows 離線驗收首次遇到 PowerShell 模組衝突，改用 PowerShell 7 後通過。原封 Windows 玩家另通過 [DXR 日光測試](M16_PLAYER_DXR.md)。
- 雙城、四組連線、兩平台 SDK、編輯器、移門後的跨平台回放、路燈修改和 Blender 烘焙均已核對。全部清單成員共 2,547 份。讀檔及模組載入見[程序追蹤](M20_TRACE.md)。
- 舊檔遷移、前版升級、回退及故障實驗共 248 次安裝工具命令、58 次玩家啟動。14 次注入中斷均復原。另用[前版更新器實測本機 HTTPS](M20_TIDE_UPDATE.md)，安裝失敗後保留進度，重送成功後仍可讀取原檔。

核對保留的實測資料時，輸出選用新的檔名。

```powershell
python -B scripts/m20_tide_report.py .runtime/m20/tide
python -B scripts/m20_preview_report.py .runtime/m20/tide --delivery --authoring --previous-index .runtime/m20/beacon/packages/index.json --output .runtime/m20/tide-recheck.json
```

## 本機交付 17b4d51a

驗收根目錄為 `.runtime/m20/beacon/`。對應的[驗收摘要](M20_PREVIEW.json)記錄發行 ID、產品及證據雜湊。交付目錄是 `dist/B3D-M20-preview-17b4d51a/`。索引 SHA-256 為 `66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec`。

| 案例 | 從實際交付包驗證的行為 |
|---|---|
| A01 | [離線工具](M20_HOST.md)在 Windows 和 WSL Ubuntu 核對 148 份檔案。另用玩家回放工具在 Windows D3D12、Vulkan 及 WSL Vulkan 分別繪製 2,162、2,707、2,802 幀。三條路線重開都於第 5,207 步返港，和無視窗結果一致。幀數只記錄畫面產生次數。[程序追蹤](M20_TRACE.md)另有 21 和 15 項檢查。 |
| A02 | [專服](M20_HEADLESS.md)四組連線共 32 筆操作，六欄交握符合索引。兩平台各自執行兩個萬人城市，進度、行動與狀態摘要一致。另以專服單獨啟動，非目標世界仍停在第 0 步。 |
| A03 | [SDK](M20_SDK.md)兩端各執行九條命令與外部消費端測試。不相容模組及錯誤摘要拒絕後，現行模組仍可保存狀態 44。 |
| A04 | [路燈](M18_LAMP.md)由 120 調至 320 cd，兩端編輯器各由另一個 CLI 核對同一版本。移門後任務由第 5,207 改到第 5,205 步完成，兩平台各兩次對向回放均通過。原封編輯器外接 Blender 4.5.18 LTS 進行[基色及粗糙度烘焙](M11_BAKE.md)，Windows 另從包內 CLI 發出 23 次 [DXR 查詢](M16_DXR.md)。 |
| A05 | 八包以相同輸入獨立重封後逐位元相同，缺授權或竄改檔案皆遭拒絕。[獨立重編對照](M20_REBUILD.md)的 2,307 個產品檔相同。保留同一組發行資料時八包逐位元相同，另建工作空間的發行身分及來源附件則不同。缺少 Linux SDK 實測證據時，[八格核對](M20_VERIFY.md)僅標記該格缺件並阻擋通道切換。 |
| A06 | 本機 preview 同代競爭只有一個成功，重送勝方不重複提交，過期、未授權與損壞的候選均拒絕。通道歷史見 `channels.json`。 |
| A07–08 | [安裝升級](M20_SAVE.md)由 `4611d0e3` 跨格式遷移及從 `67d3b968` 同格式升級，兩端共 114 次安裝命令與 34 次玩家啟動。回退到前一版仍能讀新版進度。[故障測試](M20_FAULT.md)另有 134 次安裝命令與 24 次玩家啟動，14 次中斷由測試版注入，正式版恢復並清除確認歸屬的舊版本。修改、開啟中及無法確認的內容會保留。 |

### A07 選配更新器

另行交付的[更新器](M20_UPDATE.md)位於 `dist/B3D-M20-updater-17b4d51a/`。兩個壓縮檔均包含依賴清單及逐檔建置紀錄。[建置方式](M20_UPDATER_BUILD.md)及[驗收摘要](M20_UPDATE_RESULTS.json)可用於比對。兩個平台各驗證 22 次命令及 32 次本機 HTTPS 請求。拒絕未受信任的伺服器憑證、缺簽、錯簽、過期與降版。批次更新中一個安裝根版本不符時，另一個仍成功，重送也保留該次成功。停止倉庫後共四個安裝根離線返港，終態與八包基準相同。Windows 編輯器的獨立續傳實驗重用 4 MiB，補下四塊。實驗使用短期測試金鑰，未建立公開更新服務。

在保留本機報告的工作樹執行 `python -B scripts/m20_update_report.py`，會比對兩個壓縮檔、內附的依賴清單、執行檔、安裝器和玩家終態。原始 HTTPS 證據位於 `.runtime/m20/update-check/locked-zip-windows.json` 和 `.runtime/m20/update-check/locked-tar-linux.json`。續傳使用 `.runtime/m20/resume-update-final.json`，由同一個 Windows 更新器執行檔產生。

### 其他交付包實測

| 案例 | 結果與適用範圍 |
|---|---|
| A01、A02 [最小執行環境](M20_MINIMAL.md) | WSL2 隔離玩家和專服，沒有掛入 GPU、顯示服務、工作樹或 Python。玩家從第 300 步重開後返港。專服兩個世界從第 12、0 步重開，再推進為第 12、3 步。 |
| A07 [舊存檔復原](M20_UPDATE_SAVE.md) | 預算不足、錯誤簽章及中途斷線均保留安裝指標、舊版執行檔和玩家原檔。兩平台各在三種失敗及重試成功後離線續玩，八次終態一致。 |
| A07 [檔案系統容量](M20_SPACE.md) | Linux 私有 tmpfs 可用 6,082,560 位元組而需要 11,668,628 位元組。安裝器在複製前拒絕，原安裝根逐檔不變。釋出空間後原請求成功。 |
| A07 [安裝與傳輸成本](M20_COST.md) | 九次本機安裝均通過。前版與本版的雙平台玩家及編輯器包沒有可重用的相同區塊，跨版仍需完整下載。同版重組節省傳輸，整次安裝時間仍受解壓和檔案核對影響。 |
| A07 [專服及 SDK 更新](M20_UPDATE_PRODUCTS.md) | 兩平台均從前版安裝升級到本版。重送不再下載產品。這項測試核對檔案及 CLI，執行中的專服另行處理。 |
| A08 [雙根共用快取](M20_SHARED.md) | 第二個安裝根從同版已驗證區塊重組，第一個安裝根回退及移除新版後，另一根的玩家進度和編輯器 CLI 仍可用。保留下載快取，未啟用自動回收。 |
| A08 [專服交接](M20_HANDOVER.md) | 兩份執行檔相同的獨立重建包可交接。前版 `67d3b968` 與本版模擬契約不相容，控制器拒絕切換，舊連線仍能推進。排空只涵蓋經控制器送入的請求。 |

另以[檢查點診斷版](M20_HANDOVER_COMPAT.md)驗證兩平台不同執行碼的雙向交接。原生客戶端重連後能延續上一版的輸入序號。新舊專服的六欄契約完全相同，未驗證跨契約遷移。

### 原八包重驗

使用下面的命令重驗這批資料。測試結果只適用於本機 Windows 及 WSL，Linux 使用 llvmpipe。獨立乾淨系統、無 GPU 實機、異機負載及簽核仍待完成。

```powershell
python scripts/m20_preview_report.py .runtime/m20/beacon --delivery --previous-index .runtime/m20/harbor/packages/index.json --authoring --output .runtime/m20/beacon/checked.json
```

## 前版 67d3b968

八個封裝位於 `dist/B3D-M20-preview-67d3b968/`。完整版本為 `67d3b968251a10c039ebb407f85ecbd0d29270eb4907ca7b30c00c7b133d90b9`，索引 SHA-256 為 `91d0c72e940cf50c739692a395f331d0efc75ccbdfa43115b4f70c9135977512`。[前版驗收摘要](M20_PREVIEW_67d3b968.json)列出產品、原始證據和終態的雜湊。下面的相對路徑以 `.runtime/m20/harbor/` 為準。

| 案例 | 本次結果 |
|---|---|
| A01 | Windows RTX 4060 的 D3D12、Vulkan 分別繪製 2,941、3,716 幀，WSL2 的 Vulkan 使用 llvmpipe 繪製 3,864 幀。三者在第 5,207 步返港，重開後與無視窗基準一致。幀數只用來確認有繪圖。兩平台程序追蹤見 `trace-windows` 和 `trace-linux`。 |
| A02 | [兩端最佳化專服](M20_HEADLESS.md)與兩端玩家四種配對通過。每端另啟動兩座各一萬人的城市，種子 42 和 43，各推進 13 步，每城完成 13,000 次移動，跨平台結果一致。 |
| A03 | [兩個獨立 SDK](M20_SDK.md)均編譯範例、載入模組並拒絕錯誤 ABI 及摘要，原模組仍能推進至 44。 |
| A04 | [編輯器改路燈](M18_LAMP.md)時兩端均保留原始範例。光強從 120 調至 320 cd，軟體預覽的燈下計算照度從 17.75 升至 47.34 lx，另開 CLI 讀回相同版本。另將門從 605 移至 606，四次對向重播均與來源相符。 |
| A05–06 | 八包同輸入重封逐位元相同。缺授權或更改成員時內外層均拒絕。預覽通道同代競爭僅一次成功，重送、過期、權限、損毀和回退均有檢查。尚待從源碼全量重建比對。 |
| A07–08 | 從存檔格式第一版的 `4611d0e3` 升級，兩端共 76 次安裝操作及 22 次玩家啟動。Windows 編輯器首測 75 秒超時，改為 240 秒通過，保留兩份報告。[雙向重播](M20_SAVE.md)中預設與移門存檔分別為 5,207 和 4,905 步。 |

Windows 與 WSL 共用主機。仍需乾淨系統、無 GPU 服務機、跨機網路、指定硬體效能及正式簽核。這批檔案僅供本機驗證。重驗目前的資料時使用下列命令。

```powershell
python scripts/m20_preview_report.py .runtime/m20/harbor --editor-win install-editor-win-240.json --delivery --output .runtime/m20/harbor/checked.json
```

### 離線移機與安裝中斷

[主機工具](M20_HOST.md)從交付壓縮包解壓並核對清單。兩平台各測一次完整圖形流程及一次單獨專服。三條圖形路線終態皆為 `50d575e9…`，專服推進一個世界 12 步，另一世界停在 0。兩平台各有兩次錯誤索引或封裝被拒絕。工具無法證實主機乾淨，這些測試仍使用本機。

[故障復原測試](M20_FAULT.md)包含兩端正式安裝器和獨立建置的測試版，共 120 次安裝命令和 24 次玩家啟動。每端注入七次中斷，重啟時確認版本指標和兩份存檔。這批安裝器在取消登錄後立即中斷移除會留下未登錄目錄，重送也不回收容量。摘要的 `physical_removal` 保留為假。未模擬真實斷電或線上簽章服務。

## 前版跨平台原生玩家與獨立伺服器

前版 `e02a30329e931b999d2fce53f62541a69153c4e736d8bd0b453cf201a3bd8f1e`。本機八包、索引和校驗碼位於 `dist/B3D-M20-preview-e02a3032/`。索引 SHA-256 是 `fdcee5f31f5ef4ad2a7766e6a01fc6ac3844bbb0859dd358de47bd4fd59598a7`。該次驗收記錄各包雜湊、顯示裝置、幀數與原始報告雜湊。下文相對路徑以 `.runtime/m20/walk/` 為準。

| 案例 | 已確認的結果 | 限制 |
|---|---|---|
| A01 | `route-win/` 的 D3D12 和 Vulkan 各繪出 4,121 和 2,997 幀，`route-linux/` 的 Vulkan 繪出 4,843 幀。每條路線經七個檢查點，第 5,207 步返港，亮燈且獎勵一次。三次遊戲重開和兩端無視窗執行的終態摘要相同。另有[依賴及裝置追蹤](M20_TRACE.md) | Windows RTX 4060 與 WSL2 llvmpipe。幀數是回放期間實際繪製數量，不能用來認定固定幀率或乾淨機器相容性 |
| A02 | [無視窗專用組態](M20_HEADLESS.md)可執行角色、浮球、NPC 和任務，無圖形音訊相依。四種配對皆通過，檢查獨立世界與錯版拒絕 | 同機回環及 WSL 標準串流橋接。Linux 專服以 Clang -O0 建置，未測異機或無顯示卡實機 |
| A03 | `comparison.json` 比對兩平台 SDK 與前版產品檔，均零異動。先前編譯及錯版拒絕見[SDK 驗收](M20_SDK_TEST.md) | 本輪僅核對原產品檔及新封裝，未在全新主機重跑工具鏈 |
| A04 | [編輯器](M18_START.md)從解壓版改門並重新編譯，兩端開門從第 2,530 步改至第 2,543 步。兩座標各兩方向的 GUI 紀錄在對端重播皆與各自來源一致。見 `door-cross/report.json` | 兩個獨立專案有不同識別碼與資產摘要。三步畫面方向提示有至多 4.44 × 10⁻¹⁶ 弧度的尾差。尚未用規格指定的路燈修改完成乾淨機驗收 |
| A05 | `archive-check/archive-report.json` 中每包兩次重封皆逐位元一致。移除授權及改動單一成員均被拒絕 | 驗證同一批輸入的重封，未驗所有工具鏈從零重編及外部簽核 |
| A06 | `channels.json` 在隔離工作空間測試兩候選同代競爭、勝方冪等重送、過期拒絕和回退。僅三次提交，損壞後無法再升版 | 僅本地 preview。未操作線上服務、外部通道或穩定通道 |
| A07–08 | [安裝與存檔](M20_SAVE.md)從前版 `4611d0e3` 更新、遷移、回退和移除。兩平台玩家和編輯器合計 76 項操作，22 次玩家啟動。舊版和新版進度均保留。預設門與移門的原生雙向重播都通過 | Windows 編輯器首輪等待 75 秒超時，改為 240 秒通過。初次報告仍在。部分較早的 Linux 錄製檔含不同浮點尾數，嚴格驗證仍可能拒絕。未驗正式簽章、共用塊回收或編輯器專案格式遷移 |

### 重驗已收集的證據

在保有原始報告與封裝的工作區執行。驗證程式會比對索引、包內清單、交握及測試使用的二進位檔。報告通過只表示所列的本地預覽證據彼此一致。產生交付目錄時若同名版本已存在會拒絕覆寫。

```powershell
python scripts/m20_preview_report.py .runtime/m20/walk --editor-win install-editor-win-240.json --output .runtime/m20/walk/checked.json
python scripts/m20_stage_preview.py .runtime/m20/walk/packages --destination .runtime/m20/verified
```

接下來是較早的候選紀錄，保留其結果用於比較與回退。

## 前版 Windows 編輯器圖形修正

八個本機預覽包位於 `.runtime/m20/graphics/packages/`。本次 release_id 為 `4611d0e336930b4f90e378c631473a2092c90449b739132a3ee23902a38c8868`，完整 `index.json` 的 SHA-256 為 `e45935761d59e85402832d5f252f8f47995887fa6fdf83f8734e7f8e4972f812`。前一版 `.runtime/m20/door/packages/` 保留供回退。未簽核與對外發布。

本次只替換 Windows editor 的 `.runtime/game/build/b3d-game.exe`，新版宿主 SHA-256 為 `a5a9b37e675416f77f060746345618b3d49d04b2bbbe49fcc2b4aae354f2556c`。Windows editor ZIP 為 19,492,646 位元組。其餘七包的產品檔內容、權限及來源元件不變，沿用下方互動門候選的玩家、網路及 SDK 實測。每包的清單、SPDX 和來源證明隨索引更新，封裝檔本身的校驗碼不同。可使用下列命令重新核對兩套索引和八對封裝。

```powershell
python scripts/m20_compare.py .runtime/m20/door/packages/index.json .runtime/m20/graphics/packages/index.json --editor-host-only --output .runtime/m20/new-comparison.json
```

以下證據路徑相對於 `.runtime/m20/graphics/`。

| 案例 | 觀察與界線 |
|---|---|
| M07 D3D12 | `m7-debug/report.json` 顯示開啟系統偵錯層，A01–A05 均通過。雙視窗各 20 輪縮放、最小化、還原與關閉，共 40 次關閉、80 次影像和 ID 比對。宿主取自解壓包，測試副本另附本機編譯的 graph7_test.exe，未將此測試程式打入產品。未重跑 Vulkan 或 G1 效能測試。 |
| M11 | `m11.log` 記錄 CPU 校正、擷取、取消、烘焙及查詢通過。`m11-release.log` 記錄 RTX 4060 的五組分群直接光照逐像素比對，最大絕對差約 7.63 × 10⁻⁶，均符合相對差 10⁻⁴ 或絕對差 10⁻⁶。193 × 173 影像派送兩次。 |
| M18 | `door-edit/report.json` 確認從新版 Windows editor 實際透過 Tk 改門、編譯、重開 CLI，開門仍為 2,530 與 2,543 步，兩次均完成任務。 |
| M20 | `comparison.json` 列出逐檔差異。`archive-test/archive-report.json` 證明兩個平台的 editor 分別重封兩次皆與原包相同，缺失授權或篡改單檔均被拒絕。 |
| Windows editor 更新與回退 | `installer-win.json` 記錄 19 次本地操作。從 door 安裝、更新至 graphics、兩版共存、切回 door、拒絕移除帶有未管理檔案的目錄、移除 graphics。過期版本、錯誤摘要、損毀來源和不足容量均被拒絕。僅使用隔離測試目錄，既有專案與原始封裝未被修改。 |

M11 新版原始碼測試要求額外的 `debug` 和 `validation_errors` 回覆欄位。這批凍結的宿主沒有該兩欄，直接執行新測試在 `m11-cluster.log` 回報 `KeyError: debug`。本機證據附上限定該宿主摘要的 `m11_a5a9b37e.py`，在關閉 M11 額外偵錯層時驗證舊版回覆、逐像素、剔除、派送和擷取查詢。此結果不表示 M11 額外偵錯訊息已驗證。

## 互動門與 NPC 更新

本機候選位於 `.runtime/m20/door/packages/`，八個壓縮檔和 `index.json` 同層。此次 release_id 為 `18ce28e35d5e9f793cb67b9cd8b126ff6fe09297c51fae7dc93a9cc063e147f9`。完整索引 SHA-256 為 `7df1db12bbeb368aa5d596d39a0e8b5eb7a5f37dc08b43db5c964600efd65391`。前一套八包保留在 `.runtime/m20/final/packages/` 作為回退基線。兩者均為本機預覽，未對外發布。

Windows 編輯器使用本次全模組宿主 `e0598b647f1263b69aba39af339b35ab4062c02a8bc4984e7b436d322e5f2dc2`。Linux 重新建置 assets、physics、play、npc，宿主為 `2227a52c09b4c1df2e1673aeff51ec8fe58188941ae63360781aee73ca96a1e1`。NPC 最佳化程式已納入，但沒有將本次封裝測試當作 NPC 效能達標的證據。獨立連線工具保留前版配對，避免將全模組的圖形和音效依賴帶入專用伺服器。

| 新版產品 | Windows ZIP 位元組 | Linux tar.gz 位元組 |
|---|---:|---:|
| player | 2,394,277 | 2,247,812 |
| server | 876,545 | 829,311 |
| sdk | 562,278 | 329,209 |
| editor | 19,471,344 | 3,205,708 |

以下路徑相對於 `.runtime/m20/door/`。

- A01 的兩份 `evidence/*/probe.json` 確認玩家完整重播、300 步預算停止並存檔、讀回後續玩皆抵達與前版相同的終點摘要。兩平台的範例匯入與另起 CLI 查詢均成功。
- A02 的 `network.json` 記錄兩個平台交叉四組、錯版拒絕和第二世界隔離。跨系統仍採 WSL 標準串流和各端 loopback。A03 的 `sdk-win/report.json`、`sdk-linux/report.json` 均從新索引解出 SDK 並通過獨立編譯、載入及錯版拒絕。
- A04 的 `door-edit/report.json` 和 `editor-linux/report.json` 記錄從解壓後 Windows 和 Linux 編輯器以 Tk 實際調整 `tower_door`，X 座標從 605 改至 606 公尺。原世界和修改後的世界各建一份清單，關閉 GUI 後另由 CLI 運行。兩平台開門均從第 2,530 步變成第 2,543 步，分別在第 5,207 和 5,205 步完成返港。兩份資產均通過驗證，Windows 缺少指定 Blender 時回傳 `MISSING_DEPENDENCY`。此例驗證門的互動，未將路燈與圖形後端案例一併認定通過。
- A05 的 `archive-test/archive-report.json` 記錄八包雙目錄重封一致，每包均拒絕移除授權與單檔異動。A06 仍採下方獨立預覽通道實驗，未將新版指向任何通道。
- A07、A08 的 `installer-win.json` 和 `installer-linux.json` 均從舊索引升至新索引，各 19 次操作符合預期。這次確實換了玩家二進位檔。更新後能以舊進度副本完成任務，回退後舊版仍能讀回原存檔並達到相同終點，移除新版後兩份進度保留。格式均為 `island.save.1`。

Windows 以 `python scripts/check_m18_door.py ".runtime/m20/door/離線 測試/windows-x64/editor" --output .runtime/m20/new-door-edit` 重現編輯測試。Linux 以 `python3 scripts/m20_door_linux.py ".runtime/m20/door/離線 測試/linux-x64/editor" --output .runtime/m20/new-door-linux` 重現，需系統 Tk 與顯示服務，本機使用 WSLg 和單獨解出的 Ubuntu Tk 套件。其餘重現命令見下方，將檢查根改為 `.runtime/m20/door`，使用本次 release_id，更新來源選用 `.runtime/m20/final/packages/index.json`。

## 前版基線及原始案例

**本地預覽，未簽核。** 測試環境為同一台主機的 Windows x64 及 WSL2 Ubuntu 26.04 x64。每包均從封裝解壓至含空格及中文路徑後執行。可核對[發行與驗證方式](M20_LOCAL.md)，實機條件見 [M20](M20.md)。

- 候選根目錄為 `.runtime/m20/final/`。以下相對路徑均以該目錄為準。封裝、測試資料及日誌是本機產物，未放入來源版本庫。
- `packages/index.json` 內的 release_id 為 `fc1f78cbb4d9acc4b4c812f7d8ab6da8b6249d69e3c53455b0530409fa009549`。完整索引檔 SHA-256 為 `faf1b8f71e5d79e22ad66020514cae7727fd5936cd96fff57533c285a9f0e7ac`。摘要只用於辨識檔案。
- `input.json` 記錄收集目錄，`verify.json` 為封裝回讀結果。實際命令、狀態碼與輸出在 `evidence/windows-x64/probe.json` 和 `evidence/linux-x64/probe.json`。兩平台分別有 21 與 23 次命令，Linux 另含玩家和伺服器的動態相依清單。
- 每個產品的 `capabilities` 和 `schema` 查詢及隨包安裝器探索皆成功。Windows editor 帶有私有 Python 與 Tk，宿主 SHA-256 為 `ebdf20b4cb909751ee5cbc0f0dc2e0a71ddcb2db5cdae0114b3552fbd3c801a0`。Linux editor 使用系統 Python 與 Tk，兩平台編輯器的原生模組集合不同，不能推定全部功能等價。

| 產品 | Windows ZIP 位元組 | Linux tar.gz 位元組 |
|---|---:|---:|
| player | 1,815,679 | 2,039,411 |
| server | 876,540 | 829,299 |
| sdk | 562,275 | 329,205 |
| editor | 18,881,448 | 2,795,661 |

## 各項結果與尚缺條件

| 案例 | 實際觀察 | 未能證實的範圍 |
|---|---|---|
| A01 | 兩平台玩家在無視窗模式完成 5,207 步，追蹤檔重播、存讀後再通關的最終摘要完全相同。另以 300 步上限故意中止任務，回傳 1、`tick_budget` 及 `saved=true`，另起程序讀檔後完成其餘 4,907 步 | 乾淨帳號、完整開檔追蹤、Vulkan 和 D3D12 分路線圖形驗收 |
| A02 | 最終解壓包的 b3d-client 與 b3d-server 通過四種 Windows、Linux 配對，包含錯版拒絕及世界隔離。證據在 `../../m15/cross-final.json` | 同系統採 loopback，跨系統使用 WSL 標準串流轉交和各自 loopback。未完成跨主機直連或無 GPU 實機檢查 |
| A03 | `sdk-win/report.json` 和 `sdk-linux/report.json` 均為本索引。外部專案建置並測試，錯誤 ABI 被拒，現行實例從 42 繼續到 44，保存後能重開。詳見 [SDK](M20_SDK_TEST.md) | 有開發工具的本機環境，未另裝乾淨系統 |
| A04 | 使用兩平台 editor 包內 CLI 初始化各自的 workspace，匯入燈塔範例，另一程序查回版本。兩份範例原檔摘要均未改變 | 尚未以最終解壓包逐平台完成改路燈、重建、試玩、橋接缺件與畫面驗收 |
| A05 | `archive-test/archive-report.json` 顯示八包分別在兩個獨立目錄從同一輸入重封，逐位元一致。每包分別移除授權、篡改單檔，外部摘要和包內校驗都拒絕。SDK 曾觀察到的 Windows 靜態庫差異經修正後兩次重編相同，見 [SDK](M20_SDK_TEST.md) | 全部產品從原始碼乾淨重編的跨目錄一致性仍待實測。重封實驗沒有跳過任何二進位檔 |
| A06 | `../preview-final/channels.json` 是獨立的 SDK 預覽實驗。兩組請求並發只有一次提交，重送結果一致，舊代次被拒，切換與回退後代次為 3。穩定版被拒，篡改後重驗使舊資格失效 | 測試未更動這一套八包的通道。未驗正式簽核或線上舊場次鎖 |
| A07 | `installer-win.json` 和 `evidence/linux-x64/install.json` 由前一個八包候選升至本候選，玩家安裝各 19 次操作符合預期。含容量預算、錯誤索引摘要、損毀來源及重送。另有 [SDK 中斷測試](M20_INSTALL.md) | 無線上信任根、簽章、實際下載中斷及實機斷電證據 |
| A08 | 玩家安裝後實際存檔。更新至新目錄，複製舊檔再前進，回退後重開舊檔。移除新版後新舊進度均未被改寫 | 前後兩套候選為同一版玩家執行檔及 `island.save.1` 格式。未完成跨格式遷移、共用塊引用或服務移交 |

兩平台完整重播及續玩終點 SHA-256 均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。Linux 玩家存檔位於允許 POSIX 私有鎖的 Linux 暫存目錄，報告另保留 `progress.json` 副本。先前在 WSL 的 Windows 掛載磁碟嘗試寫入回傳 `PERMISSION_DENIED`，該環境不支援這項權限要求。

## 重現

從原始碼目錄執行，結果請使用新目錄。以下範例在 Windows 執行，Linux 以 python3 和本機工具鏈執行相同檢查。

```powershell
$base = ".runtime/m20/final"
$index = "$base/packages/index.json"
python scripts/m20_probe.py $base --evidence .runtime/m20/new-probe
python scripts/m20_archive_check.py --index $index --output .runtime/m20/new-archive
python scripts/m20_install_check.py --pair .runtime/m20/release/packages/index.json $index --product player --report .runtime/m20/new-player.json
& .\scripts\build_m6.ps1 -EnvironmentOnly
python scripts/m20_sdk.py $index .runtime/m20/new-sdk --release-id fc1f78cbb4d9acc4b4c812f7d8ab6da8b6249d69e3c53455b0530409fa009549
```

沒有對外發布、簽署或切換至穩定通道。使用者專案與正在使用的安裝根均未作為測試目標。
