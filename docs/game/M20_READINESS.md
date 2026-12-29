# M20 本機交付與實機證據核對

[實機量測](M20_MACHINE.md)紀錄某次探測看得到的硬體與工具。[交付驗收](M20_QA.md)紀錄玩家、專服、SDK 及編輯器實際執行了哪些操作。[核對工具](../../scripts/m20_readiness.py)以發行 ID、索引與各份檔案的 SHA-256 關聯兩者，逐項列出通過的本機操作及仍欠缺的實機證據。它只讀取報告和原封套件，不啟動產品、不切換通道。

## Inlet 測量

[Inlet 核對矩陣](M20_INLET_READINESS.json)連結[本輪 40 份證據](M20_INLET.json)、[Windows](M20_MACHINE_INLET/windows-x64.json) 與 [Linux](M20_MACHINE_INLET/linux-x64.json) 建置環境清單。八格本機操作及兩端原封編輯器同機串流均完成。Windows 玩家與[編輯器試玩](M20_INLET_EDITOR_LAMP.md)各以 RTX 4060 完成 D3D12 和 Vulkan，Linux 兩條 Vulkan 路線仍使用 llvmpipe。共四條硬體路線通過，另兩條待驗。

[八格採集演練](M20_FIELD_INLET.md)均使用共用開發機，獨立實機仍為零格。重驗下列命令時請選用新的輸出路徑。另加 `--require-independent` 會得到相同矩陣並回傳 1。資格核對器另從原件重算，沒有授予資格。

```powershell
python -B -X utf8 scripts/m20_readiness.py --source .runtime/m20/inlet --manifest docs/game/M20_INLET.json --manifest-sha256 d4092ad1973248cd4e6ed005be9ba59ed36cdfafb6f77be4bc04bfeeb8172df1 --windows-x64 docs/game/M20_MACHINE_INLET/windows-x64.json e275fa0347e3521bf4db30f0eff749f80fb7c1d62b02cb647a9f7f8f239e858b --linux-x64 docs/game/M20_MACHINE_INLET/linux-x64.json e7efcea237b23eb6d94cc28fe2fa9fe888846a674e1de8e4d81e0e8973d1685c --editor-gpu .runtime/m20/inlet/lamp-gpu dda41b2121333592814734b0df0cd10d86ef34db140610dabf0dec8c05e5962c --output .runtime/m20/inlet-recheck.json
```

### 準備現場驗收

本機已核對下列離線材料。取得現場測試授權後，管理端按受測平台選取一份原封產品和同目錄的 `index.json`，另行解開採集工具。控制端保留完整發行組和實測原件。摘要須經獨立可信管道確認。

| 材料 | SHA-256 |
|---|---|
| `dist/B3D-M20-offline-c2404663.zip` | `12dfbe4f1277d16cd76863ce313a9c7baab66b56595b01a9ae0f1c12b381514f` |
| 包內 `dist/B3D-M20-preview-c2404663/index.json` | `4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60` |
| `dist/B3D-M20-field-plus-c1879b11.zip` | `c1879b110d6cc4d14d4a67f7983b10c033720288152f14069c0dcbe902678f6b` |

1. 在建置機以外準備四台不同的實體機。Windows x64 和 Ubuntu x64 各一台硬體圖形玩家機及一台沒有 GPU、顯示和音效服務的專服。兩台玩家機都需 Vulkan 1.3 以上，Windows 另需 D3D12。管理端依[實機登記](M20_INDEPENDENT.md)確認機器、執行端公鑰與獨立見證人。
2. 先對玩家及專服逐格發出挑戰，取得簽署原件、見證及四張收據。再用核准的受保護傳輸完成[四種跨實機配對](M20_FIELD_NETWORK.md)，保留配對收據。僅測同機回送無法滿足這項要求。
3. 另依[採集指南](M20_FIELD_GUIDE.md)分開準備乾淨的 SDK 工具鏈和編輯器桌面。若重置既有玩家機，先完成配對，環境變更後要重新核對登記資料。兩端編輯器都要在該次委派啟用 [`--editor-extra`](M20_FIELD_EDITOR.md)，再完成簽核及匯入。
4. 用原始資料重驗[獨立實機資格](M20_QUALIFICATION.md)。[穩定通道](M20_STABLE.md)另須管理端信任設定及三方簽核。這些本機驗收資料未授予外發權限。

## Estuary 測量

[Estuary 核對矩陣](M20_ESTUARY_READINESS.json)核對[本輪 40 份證據](M20_ESTUARY.json)、[Windows 主機清單](M20_MACHINE_ESTUARY/windows-x64.json)及 [Linux 主機清單](M20_MACHINE_ESTUARY/linux-x64.json)。八格本機操作與兩端原封編輯器同機串流均通過。Windows 玩家和[編輯器路燈試玩](M20_ESTUARY_EDITOR_LAMP.md)各使用 RTX 4060 完成 D3D12 及 Vulkan 驗收。WSL2 的玩家與編輯器 Vulkan 均使用 llvmpipe，硬體合計四條，另兩條未驗。

建置期間先量測 [Windows NTFS](M20_MACHINE_ESTUARY/preflight/windows-x64.json)、[WSL2 建置磁碟 9p](M20_MACHINE_ESTUARY/preflight/linux-build-volume.json) 及 [WSL2 暫存目錄 tmpfs](M20_MACHINE_ESTUARY/preflight/linux-x64.json)。封裝後以相同建置磁碟重新量測，綁定原封索引 `f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674`。兩平台的系統、CPU、記憶體、裝置、程式庫及工具均與各自建置時的量測一致。預檢沒有發行識別，不計入資格。

[外機採集演練](M20_FIELD_ESTUARY.md)使用共用開發機。獨立實機仍為零格，另以[資格核對器](M20_QUALIFICATION.md)重算原件後未取得資格。下列命令重驗時需選用新的輸出路徑，附加 `--require-independent` 會得到相同矩陣並回傳 1。

```powershell
python -B -X utf8 scripts/m20_readiness.py --source .runtime/m20/estuary --manifest docs/game/M20_ESTUARY.json --manifest-sha256 8cfebe4210b2b25a526d81b45dd2537575ebd4fb71c203b46396c3f21153a1bf --windows-x64 docs/game/M20_MACHINE_ESTUARY/windows-x64.json 4c0d0971d4716a10b09bf37204261f2c27b19b968985e63d82412e607bd0a438 --linux-x64 docs/game/M20_MACHINE_ESTUARY/linux-x64.json ded16a5c366928a2db4623aff874351645f3bc7f64e667f04374bcebcfc647dd --editor-gpu .runtime/m20/estuary/lamp-gpu c44b395b6d42c682b359b1d339b2dc6bcd8a9b2be8879549bb909cf3d768ad07 --output .runtime/m20/estuary-recheck.json
```

## Causeway 測量

[Causeway 核對矩陣](M20_CAUSEWAY_READINESS.json)對照[本輪 40 份證據](M20_CAUSEWAY.json)與兩份建置機量測。八格本機工作流及兩端原封編輯器同機串流均完成。Windows 玩家和[編輯器路燈試玩](M20_CAUSEWAY_EDITOR_LAMP.md)各有 D3D12 和 Vulkan 硬體紀錄。Linux 兩條 Vulkan 路線使用 llvmpipe，合計硬體路線為六條中的四條。

[外機採集演練](M20_FIELD_CAUSEWAY.md)來自同一開發機及其 WSL2。八格獨立實機皆未驗證。加入 `--require-independent` 會得到相同矩陣並回傳 1。[資格核對器](M20_QUALIFICATION.md)另從原件重算，確認獨立硬體、跨實機配對、編輯器互動與串流仍缺授信。重驗請指定新的輸出路徑。

```powershell
python -B -X utf8 scripts/m20_readiness.py --source .runtime/m20/causeway --manifest docs/game/M20_CAUSEWAY.json --manifest-sha256 17cacb381b996392c9ad38d893d3f76a64b3ebbd4c0d6255e1c6f08651abe7a3 --windows-x64 docs/game/M20_MACHINE_CAUSEWAY/windows-x64.json 6f5e184a51b9098e0b7a99b4a31b0b52e2ea226dd2e937d8e9a0c070756be083 --linux-x64 docs/game/M20_MACHINE_CAUSEWAY/linux-x64.json e4012820bb28b6544c76b36b633b6f1c9892e044b2361731bff39b3582bef642 --editor-gpu .runtime/m20/causeway/lamp-gpu 4fd415d597680cc8b6b3db0a5a7a6e9ba79789a5a18690f7c8bc513f2bdbeb7e --output .runtime/m20/causeway-recheck.json
```

## Headland 測量

[Headland 核對矩陣](M20_HEADLAND_READINESS.json)對照 [40 份證據清單](M20_HEADLAND.json)及兩份主機量測。八格本機操作均完成，獨立實機為零格。Windows 玩家與編輯器各通過 D3D12 和 Vulkan，Linux 兩條 Vulkan 路線使用 llvmpipe，硬體驗收仍缺兩項。

新增的兩份串流報告各自綁定原封編輯器、內附專服與同平台的獨立專服。兩端玩家與觀眾均收到第 1、2、3 步，末步套用、可見及權威狀態摘要一致，專服正常關閉。`editor_stream.scope` 為 `local_editor_loopback`，未驗證跨實體機連線。兩份報告即使同時從清單移除，[封裝檢查](M20_VERIFY.md)也會根據原封內容要求補齊。

重跑時指定新的輸出路徑。加上 `--require-independent` 可以另行檢查外機資格，本次缺少獨立外機驗收，該模式應回傳 1。

```powershell
python -B -X utf8 scripts/m20_readiness.py --source .runtime/m20/headland --manifest docs/game/M20_HEADLAND.json --manifest-sha256 870ed54fff31b757278d792ed52e11ee74002c94a1f662c24cae5b5806c35977 --windows-x64 docs/game/M20_MACHINE_HEADLAND/windows-x64.json 534c62fee88ffde9f1af39cddedbfe9c90fb648a24e748392e33127d72c024fd --linux-x64 docs/game/M20_MACHINE_HEADLAND/linux-x64.json 2889f850187c11c1156f71cf5f33edee6720f16448b97b6e6bee06bf3d85b269 --editor-gpu .runtime/m20/headland/lamp-gpu 1560519a6abc556718b76d5448231b2e43c423924112aae9d1fa12d0d60735e7 --output .runtime/m20/headland-recheck.json
```

## Seawall 測量

[八項本機操作](M20_SEAWALL_READINESS.json)均已完成。[編輯器路燈](M20_SEAWALL_EDITOR_LAMP.md)使用重測後逐張核對時間步的資料。Windows 硬體路線四項，WSL2 軟體路線兩項，獨立主機零項。保留現有結果，另選新檔案重驗。

```powershell
python -B -X utf8 scripts/m20_readiness.py --source .runtime/m20/seawall --manifest docs/game/M20_SEAWALL.json --manifest-sha256 81592be0e646a88ec3e1963ac6c67ff9cbfc9fa12f13b76259c32cbaad2c90ed --windows-x64 docs/game/M20_MACHINE_SEAWALL/windows-x64.json 97378813fb7cc39592d209665717369ebec94c32e2db7dd6f3906c5d689f1f36 --linux-x64 docs/game/M20_MACHINE_SEAWALL/linux-x64.json 86116d221e7bffaec6246da38b6ef228b86d6ec364fd25af9e08a5708f2a1c9e --editor-gpu .runtime/m20/seawall/lamp-gpu-fixed 88e9ad5183ce97a3c4afa093f821833d4953a60e28720a8664b56903bae5ee40 --output .runtime/m20/seawall-recheck.json
```

## Harborlight 測量

[逐項核對](M20_HARBORLIGHT_READINESS.json)包含兩個原封編輯器的路燈測量。八項本機工作流完整，已驗明四條硬體圖形路線。獨立機器與正式發行仍未核准。重跑時在原驗收機器的倉庫根目錄執行以下指令，保留現有證據。

```powershell
python -B -X utf8 scripts/m20_readiness.py --source .runtime/m20/harborlight --manifest docs/game/M20_HARBORLIGHT.json --manifest-sha256 e7f6848e8286a0a2548730e91dbe005a39bdb0e25089251f1b95720963c476a0 --windows-x64 docs/game/M20_MACHINE_HARBORLIGHT/windows-x64.json 3e14abbfc10366542e0292715c597e1b7639c8425348a2a8ae1b9cd7eb508880 --linux-x64 docs/game/M20_MACHINE_HARBORLIGHT/linux-x64.json 2936118ee122c46e618f0796d5e1a6ded5724d063cac8f1e35d228c522ebcfca --editor-gpu .runtime/m20/harborlight/lamp-gpu 1b162bf09835ca3ee61a4e345265063d5e34c3861a5519fb02a9574b753e81eb --output .runtime/m20/harborlight-recheck.json
```

## Foundry 測量

[原始交付資料的八格報告](M20_FOUNDRY_READINESS.json)使用索引 `80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b` 和兩份[主機清單](M20_MACHINE.md)。本機操作八格均通過。以下圖形計數只涵蓋原始交付資料。獨立實機驗證仍為零格。

| 產品 | Windows x64 | Ubuntu x64，WSL2 |
|---|---|---|
| 玩家 | 讀取存檔後完成返港。RTX 4060 上 D3D12 與 Vulkan 均有畫面和程序追蹤 | Vulkan 以 llvmpipe 執行，具備回放、畫面及存讀證據。雖可探測到 RTX 4060，未計入硬體圖形 |
| 專服 | 兩個實例狀態互不影響，錯版遭拒，程序追蹤未見受檢媒體服務 | 同樣通過。兩端四組連線以本機回送及 WSL 標準串流交接，未驗跨實體主機 |
| SDK | 原封工具可建置、檢視、執行模組及拒絕錯誤 ABI。事後環境清單缺 MSVC 及 Ninja 版本 | 同樣通過，清單有 Clang、CMake、Ninja 版本 |
| 編輯器 | 已核對改燈、編譯、試玩及重讀。原始燈光畫面使用軟體路線 | 同樣使用軟體路線。兩平台共三條編輯器硬體圖形路線須另驗 |

原始交付的六條必要圖形路線有兩條驗到硬體。後端的判斷取自[完整路線和程序追蹤](M20_TRACE.md)，不以 API 載入器、開發機的顯示卡或一組光線查詢推定。玩家必須逐後端核對版本、設備、畫面、順序抵達地標、存讀、獎勵與最終摘要。Vulkan 要求至少 1.3，回退、版本不合或裝置不一致均不採計。

另用相同編輯器封裝補驗[路燈編輯後的試玩畫面](M20_EDITOR_LAMP.md)。[補驗後矩陣](M20_FOUNDRY_READINESS_GPU.json)核對了三條新增路線，每條各四張畫面。Windows 的 D3D12 和 Vulkan 確認使用 RTX 4060，Linux Vulkan 使用 llvmpipe。六條路線共四條驗到硬體。即時編輯視口、獨立乾淨電腦及指定效能環境皆未因此取得資格。

## 從本機封存重新核對

使用 Python 3.11 以上。在倉庫根目錄執行，`--source` 要包含當次完整 QA 資料與 `packages/`，單獨的離線 ZIP 沒有全部原始證據。各項摘要應由獨立可信紀錄取得。範例使用已測 [Foundry 摘要](M20_FOUNDRY.json)，保留原始位元組及換行。

```powershell
python -B -X utf8 scripts/m20_readiness.py `
  --source .runtime/m20/foundry `
  --manifest docs/game/M20_FOUNDRY.json `
  --manifest-sha256 580a811be46112e1e2f9d976a82a820496038710fe2910d228439f7ec9f7b99c `
  --windows-x64 docs/game/M20_MACHINE_FOUNDRY/windows-x64.json 303550c8b4d281173efb67d4ddc2fe0cd47728189f39da4a3c0bbb482dd60a4c `
  --linux-x64 docs/game/M20_MACHINE_FOUNDRY/linux-x64.json 99ae9d6b03eeb656f451a0e46a424ce8ae595c022d4a229a08e7209c41d23cea `
  --output .runtime/m20/foundry-readiness.json
```

若有另行封存的編輯器路燈圖形結果，可加 `--editor-gpu DIRECTORY SHA256`。使用同版的兩個原封編輯器，逐一重算兩次路燈版本的畫面及照度，核對該次編輯器包、建置 ID、清單、路燈報告、後端、裝置和版本。這項證據適用於編輯後的試玩畫面，編輯器即時互動視口另列未驗。

如要複驗 Foundry 補測，在上方命令把 `--output` 那行換成下面兩行。

```powershell
  --editor-gpu .runtime/m20/foundry/lamp-gpu 5fa1c6a43fcb67707f444e14098cc9d553fd1f58f6d2b2ac00d552edbd0ae413 `
  --output .runtime/m20/foundry-readiness-gpu.json
```

## 判讀與故障處理

若另有外機現場紀錄，依[外機登記與複驗](M20_INDEPENDENT.md)事前登記並逐次匯入，再加 `--independent STORE POLICY SHA256`。只給 `--require-independent` 而未提供登記資料時，獨立實機仍是零格。該旗標要求[完整實機資格](M20_QUALIFICATION.md)，即八格與六條硬體路線、四種跨實體機連線、兩端編輯器視窗，及內附專服版本的兩端編輯器串流。八格已驗但額外項目缺失時，`clean_host_verified` 仍可為真，`checks.independent_requirements_complete` 為假，結束碼為 1。

- `--output` 限用新的檔名，省略時輸出完整 JSON。程式建立一次性核對目錄，複製固定名稱清單內的原封包和證據，交由[原有封裝檢查](M20_VERIFY.md)核對。它不會在舊報告目錄建立或改寫 `checked.json`。
- `items[].capabilities` 分開列出啟動、可玩、可連線、可編輯及可開發。只對相關產品填寫 `local` 或 `unverified`。不適用的操作為 `not_applicable`。缺少或損壞一格實測資料時，該格的本機操作不授信，其他格仍可查閱。少一個必要包或重複同一組合的索引無法進入核對。
- `blockers` 列出每條缺少硬體實測的必要圖形路線。`hardware_graphics_gaps` 另附平台、產品、後端、原因和實際裝置。補測後仍欠 Linux 玩家與 Linux 編輯器的硬體 Vulkan 路線。
- `inventories` 顯示平台、實機清單摘要、裝置及工具。原封包驗收與環境探測分開執行，不能以同一發行 ID、時間或相同設備名證明測試時使用該設備。看不到指令或版本只代表該次量測缺件。清單自述已驗乾淨環境、授權或驗證圖形均不接受。
- `reference_profiles` 對照 [G1、G2、S1](VALIDATION.md) 目標型號列出差異。作業系統可見記憶體不一定等於安裝容量，尚需獨立核對裝機、時脈、儲存與計時條件。主機上有顯示卡、專服沒有載入圖形服務，也不能推出整機無可用 GPU。
- 結束碼 0 代表本機核對通過並有同版環境紀錄。1 代表有缺件、資料不符或指定的條件未達。2 代表輸入無法驗證、索引非完整矩陣或輸出檔無法建立。加 `--require-independent` 時必須有獨立實機證據。現有本機格式無法證明實機身分，Foundry 此項回 1，仍保存完整報告。穩定通道、簽署、外部發行和授權另行處理。

執行 `python -B -X utf8 -m unittest tests.test_m20_readiness` 可重跑錯平台、錯摘要、偽造實機資格、圖形裝置不合和遺失證據等反例。有完整 Foundry 資料時，另在臨時副本移除 Linux SDK 的報告，應僅該格標記缺件。只有倉庫來源時此實測案例會明示略過。
