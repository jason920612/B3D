# M20 雙平台交付驗收入口

在專案根目錄開啟 Windows PowerShell 7，以 [m20_qa.py](../../scripts/m20_qa.py) 對指定的本機候選執行檢查。驗收只使用測試資料，不切換發行通道。所有執行檔、索引、控制腳本和工具位置都應由本機管理者先行核可。從待驗位置自行取得的雜湊無法證明來源。

## 入口世界與通道範圍

交付驗收使用兩種樣本。舊版只有內建 `coast`，三世界版另附 `gate` 和 `lamp`，兩者的預設入口皆為 `coast`。這是本組測試的覆蓋範圍，產品 CLI 仍可指定其他世界。驗收工具從受信的索引讀取有序集合，核對八份封裝清單的入口、來源與版本。每個玩家和編輯器包都須附上兩個編譯世界對應的 `worlds/<ID 的 SHA-256>.json`，檔案摘要須符合索引。單世界舊包、專服和 SDK 均不附這兩份內容。

沿用 40 份證據時，兩端預設路線仍須在第 5,207 步完成，與舊檔升級、回退、移除後重開的摘要一致。跨世界集合的安裝升級不會共用發行通道。[通道反例](../../scripts/m20_channel_faults.py)只對該索引的完整集合做隔離驗收。三世界版還會以單世界請求讀取同一個索引，要求 `INVALID_ARGUMENT`。清單檢查不代表已在實機進入額外世界。

用 `python -B -m unittest discover -s tests -p test_m20_qa_worlds.py` 可核對兩種樣本、錯誤入口、內容互換、遺漏或重複宣告，以及隔離工作空間內的通道範圍。

## Inlet 實測

[候選 c2404663](M20_INLET.json) 的索引 SHA-256 為 `4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60`。這次以 Estuary 為前版，使用同一份 525 項快照建立兩端正式版及中斷測試工具。Windows 六行編譯與連結參數對照見 `.runtime/m20/inlet-fault/windows-flags.json`。

[預覽通道驗收](../../scripts/m20_channel_pair.py)同時核對前版整合報告的 SHA-256、發行識別與索引摘要。前版是 Causeway 時，`gate` 與 `lamp` 轉用可攜來源，兩個世界的修訂與內容摘要都必須改變。前版是 Estuary 時，兩項摘要都必須維持原值，各產品的 `worlds/` 不得有檔案差異。本次三代通道依序為 Estuary、Inlet、Estuary。錯誤世界集合、錯誤前版、過期代次及損壞封裝均遭拒。

兩組實測使用 `--require-editor-streams`，共收錄 40 份證據。每組結束時八包的 2,567 份成員均與原包相符。下列原始紀錄位於 `.runtime/m20/inlet/qa-runs/`。

| 階段 | 紀錄目錄 | 實測結果 |
|---|---|---|
| `install trace edit` | `1798568976752423700` | 248 道安裝命令、58 次玩家啟動、14 次中斷、[雙端追蹤](M20_TRACE.md) 36 項、兩門位跨平台重播與路燈照度讀回均通過 |
| `author host route report` | `1798569362946722100` | 雙端 Blender 烘焙、Windows DXR 96 項解析檢查、四份離線主機報告 148 個檔案與三條圖形路線均通過 |

雙端參考運行、三次重播及三次重開都讀到索引指定的內建 `coast` 修訂，第 5,207 步終態與 Estuary 相同。Windows D3D12、Windows Vulkan 及 WSL2 Vulkan 分別繪製 4,898、3,697、5,017 幀。Linux 使用 llvmpipe，未評定硬體 GPU 支援或效能。另有 18 個編輯器串流變異遭拒，見 `.runtime/m20/inlet/stream-qa-negatives.json`。

## Estuary 實測

[候選 870b9c65](M20_ESTUARY.json) 的索引 SHA-256 為 `f304167a83b0fd6f7eba3f184fa3959ef401ca0a52ab5a7f69c5ab81342b5674`。前版採 Causeway。兩平台的中斷測試工具與正式工具均由同一份 525 項快照建置。Windows 六行編譯與連結參數對照見 `.runtime/m20/estuary-fault/windows-flags.json`。

本次[預覽通道驗收](../../scripts/m20_channel_pair.py)把經前版索引核對的八包副本放進隔離工作空間，讓兩版競爭同一個三世界通道。首代由 Estuary 取得，第二代切換至 Causeway，第三代回退至 Estuary。以單世界讀三世界索引得到 `INVALID_ARGUMENT`。代次正確但預期前版錯誤得到 `REVISION_CONFLICT`，未改變通道歷史。兩端玩家及編輯器的 `gate`、`lamp` 清單版本與內容摘要皆相對前版改變，並與[獨立原生試玩](M08_PORTABLE_NATIVE.json)使用的兩份可攜資產一致。

兩組皆使用 `--require-editor-streams`，收錄 40 份證據。每組結束時八包的 2,567 份成員均與原包相符。原始紀錄位於 `.runtime/m20/estuary/qa-runs/`。

| 階段 | 紀錄目錄 | 實測結果 |
|---|---|---|
| `install trace edit` | `1798566986114923800` | 248 道安裝命令、58 次玩家啟動、14 次中斷、[雙端追蹤](M20_TRACE.md) 36 項、兩門位跨平台重播與路燈照度讀回均通過 |
| `author host route report` | `1798567323530829900` | 雙端 Blender 烘焙、Windows DXR 96 項解析檢查、四份離線主機報告 148 個檔案與三條圖形路線均通過 |

雙端參考運行、三次重播及三次重開都回報索引所列的內建 `coast` 修訂，第 5,207 步終態與 Causeway 一致。Windows D3D12、Windows Vulkan 及 WSL2 Vulkan 分別繪製 4,733、3,611、4,925 幀。Linux 使用 llvmpipe，未評定硬體 GPU 支援或效能。另查編輯器即時串流，18 項變異皆遭拒，見 `.runtime/m20/estuary/stream-qa-negatives.json`。

## Causeway 實測

[候選 b9b07bbf](M20_CAUSEWAY.json) 使用三世界索引 `551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727`。安裝升級以 Headland 為相鄰舊版，發行通道限定同組的 `coast`、`gate`、`lamp`。兩平台的中斷工具與正式工具均從同一份 525 項快照編譯。Windows 另核對六行編譯與連結參數，見 `.runtime/m20/causeway-fault/windows-flags.json`。

按下方 Windows 入口設定參數，使用 `--require-editor-streams` 並分段執行。三組的命令與日誌保存在 `.runtime/m20/causeway/qa-runs/` 下。

| 階段 | 紀錄目錄 | 驗收結果 |
|---|---|---|
| `trace edit` | `1798564001947204400` | [雙端追蹤](M20_TRACE.md)共 36 項，路燈照度皆由 17.75 改為 47.34 lux，兩個門位的四次跨平台重播通過 |
| `install` | `1798564159049708600` | 248 道安裝命令、58 次玩家啟動、14 次中斷，升級與回退後的任務終態相同 |
| `author host route report` | `1798564400666687800` | 雙端 Blender 烘焙、Windows DXR 96 項解析檢查、四份離線主機報告 148 個檔案及三條圖形路線均通過 |

三次實測後核對八包各次共 2,567 份成員，未發現額外或變動的檔案。摘要涵蓋 40 份證據，包含兩平台 SDK、伺服器及玩家交叉連線與編輯器即時串流。另有 18 個串流變異全部遭拒，見 `.runtime/m20/causeway/stream-qa-negatives.json`。

Windows D3D12、Windows Vulkan 與 WSL2 Vulkan 分別繪製 4,405、3,335、4,560 幀。雙端參考運行、三次圖形重播及三次讀檔都回報索引指定的內建 `coast` 版本，第 5,207 步終態與 Headland 相同。Linux 測試使用 llvmpipe，未評定硬體 GPU 支援或效能。

## Headland 實測

[候選 9a535727](M20_HEADLAND.json) 的索引 SHA-256 為 `8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975`，前版採 Seawall。正式及中斷測試安裝器來自同一份 511 項快照。Windows 編譯參數比對見 `.runtime/m20/headland-fault/windows-flags.json`。以下兩次使用同一套工具和索引參數，完整命令及輸出分別保存在 `.runtime/m20/headland/qa-runs/1798558973233751900/`、`1798559355441719700/`。

```powershell
python -X utf8 -B scripts/m20_qa.py @qa --require-editor-streams --steps install trace edit
python -X utf8 -B scripts/m20_qa.py @qa --require-editor-streams --steps author host route report
```

- 兩次核對八包共 2,557 份成員，內容皆符合原始清單。交付報告收錄原有 38 份證據及兩份即時串流報告。編輯器所附專服與各平台獨立發行的專服符合相同摘要。兩端玩家及觀戰者均連續取得第 1 至 3 步，套用、顯示及專服摘要一致，交握與關閉均通過。移除報告、替換程式摘要、錯誤交握、缺失觀戰者、跳步等 18 項變異均遭拒，另見 `.runtime/m20/headland/stream-qa-negatives.json`。
- 兩端共 248 道安裝命令、58 次玩家啟動、14 次中斷。四份正向主機報告核對 148 份檔案。兩平台均拒絕錯誤索引與損壞封裝，路燈修改後讀回值均由 17.75 升至 47.34 lux。門位測試的四次跨平台重播均通過，目標方向的最大絕對差為 `4.44e-16`（取三位有效數字）。
- Windows D3D12、Windows Vulkan 及 WSL2 Vulkan 分別繪製 4,669、3,489、4,793 幀，三條路線均於第 5,207 步完成。Linux 走 llvmpipe 軟體路徑。本次只檢驗功能，未據此認定實體 Linux GPU 或效能達標。

## Seawall 實測

[候選 489a94d4](M20_SEAWALL.json) 以 Harborlight 為相鄰舊版，索引 SHA-256 為 `d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923`。兩端的中斷測試工具各自由同一份 499 項快照編譯，與正式工具核對通過。Windows 的編譯參數對照見 `.runtime/m20/seawall-fault/windows-flags.json`。

第一組 `install trace edit` 和第二組 `author host route report` 的原始紀錄分別位於 `.runtime/m20/seawall/qa-runs/1798556088125537100/` 及 `1798556402360361100/`。兩次完成時八包共 2,555 份清單成員都與原包一致，沒有多餘檔案。

- 兩端共 248 道安裝命令、58 次玩家啟動、14 次中斷。升級、回退、移除後的玩家終態一致。四份離線主機正向報告共核對 148 份檔案，兩端分別拒絕錯誤索引與損壞封裝。
- Windows D3D12、Windows Vulkan 及 WSL2 llvmpipe 各繪製 1,426、1,558 及 2,770 幀。三條圖形路線重開後都於第 5,207 步返港，未切換圖形後端。這些資料只證明此次完成繪圖，不代表效能合格。Linux 未使用實體 GPU。

## Harborlight 實測

[候選 6206af89](M20_HARBORLIGHT.json) 的發行索引 SHA-256 為 `36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d`，相鄰舊版為 Foundry。兩端正式版及中斷工具均以相同原始碼快照重編。Windows 兩版的 Ninja 編譯選項逐一比對，排除故障巨集和建置輸出路徑差異後，六項定義及參數完全一致，紀錄見 `.runtime/m20/harborlight-fault/windows-flags.json`。

先執行 `install edit`，再執行 `trace author host route report`。第二組首次呼叫未帶有效索引摘要，在參數解析時停止。以已核可的完整摘要重新呼叫後通過。輸出分別位於候選 `qa-runs/1798554351928935100` 及 `qa-runs/1798554636465950200`。兩次驗收後八個產品的 2,555 個解壓成員均與清單一致。

- 雙端 248 次安裝命令、58 次玩家啟動和 14 次中斷均依預期完成。四次正向離線驗收共核對 148 份檔案，另有四次錯誤索引或封裝拒絕。
- 玩家在 Windows D3D12、Windows Vulkan 和 WSL2 llvmpipe 分別繪製 4,938、2,796、5,075 幀，讀檔重開都於第 5,207 步返港。這些數字只記錄此次繪圖活動，尚未驗證獨立實機或 Linux 硬體 Vulkan。

## Foundry 實測

候選 `72725643` 以 Breakwater 作為相鄰舊版，經 [完整彙整](M20_FOUNDRY.json) 核對八個產品和 38 份證據。兩端同源中斷工具均通過正式版比對。執行階段依序指定 `--steps install trace author edit host route report`，其中安裝另行並行。命令與輸出位於 `.runtime/m20/foundry/qa-runs/1798552204662198100/`。工具設定為 `.runtime/m20/foundry-fault/tools.json`。發行索引 SHA-256 是 `80d31d39d0e3b73cb498560ed63bce84744a02a796cbb1399689d987cb07ae4b`。

- 交付環境共 2,555 份解壓清單成員，測試前後摘要都相符，沒有額外成員。四份正向離線主機成果核對 148 份檔案。兩平台皆拒絕錯誤索引與損壞封裝。
- 雙端 248 次安裝命令、58 次玩家啟動及 14 次中斷。跨格式與相鄰升級、回退後續玩、移除與進度保留均通過。
- Windows D3D12、Windows Vulkan 及 WSL2 llvmpipe 分別繪製 4,722、3,825、4,968 幀，重開後都於第 5,207 步返港。兩端路燈照度由 17.751479 增至 47.337278 lx。四組跨平台移門重播均與來源終態相符，獨立試玩另有三步的提示方向浮點差，最大絕對值約 4.44 × 10⁻¹⁶。

## Breakwater 實測

候選 `0816f1cf` 的[完整摘要](M20_BREAKWATER.json)包含八個封裝及 38 份證據。Windows 和 WSL2 由同一份隔離來源分別編譯正式版和中斷注入版，兩端均通過 `--verify-production`，同平台的能力表只有 `test_build` 不同。實測索引及工具設定如下。僅供已有相同本機資料、已核可這些來源的管理者重驗。

| 輸入 | 本機位置或值 |
|---|---|
| 候選目錄 | `.runtime/m20/breakwater` |
| 候選索引 SHA-256 | `7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879` |
| 前版索引 | `.runtime/m20/tide/packages/index.json` |
| 前版索引 SHA-256 | `c43d1da04fef8a678476fc35eb9b67efb9ffa805f0707160346fb0c47e4e8b9a` |
| 工具設定 | `.runtime/m20/breakwater-fault/tools.json` |

分兩次執行下方命令，第一次指定 `--steps install`，第二次指定 `--steps author edit trace host route report`。原始命令和輸出位於候選內的 `qa-runs/1798548683300593500` 和 `qa-runs/1798548989121754700`。兩次完成時，八個解壓目錄的 2,547 份清單成員全部相符，沒有額外檔案。

- 雙端安裝共 248 道命令、58 次玩家啟動和 14 次中斷。跨格式遷移、回退再開及實體移除後均可續玩。
- 四份離線主機正向報告共核對 148 份檔案。兩端的錯誤索引和受損玩家包各自在預期階段被拒絕。Windows 使用 PowerShell 7。
- 圖形任務由 Windows D3D12、Windows Vulkan 及 WSL2 llvmpipe 依序繪製 5,004、3,872 及 5,126 幀。三條路線重開後皆於第 5,207 步返港，終態一致。幀數只確認實際繪圖。

## 準備候選

1. 用[本機封裝流程](M20_LOCAL.md)建立新目錄，保留 `packages/index.json`、八個產品封裝、`離線 測試/{windows-x64,linux-x64}/{player,editor,server,sdk}`。各產品檔案及清單需完整解出。不要在這些目錄內存放存檔或其他資料。
2. 由建置流程先完成 `channels.json`、`archive-check/archive-report.json`、`evidence/headless-{windows,linux,cross}.json` 和 `sdk-{windows,linux}/report.json`。這些都是完整彙整的必要輸入。封裝、編譯和專服長測各有獨立流程。
3. 指定一份已核可的前版第二版存檔格式索引，檢查相鄰版本升級。跨格式遷移和故障測試沿用 [m20_fault.py](../../scripts/m20_fault.py) 內固定的 `graphics/packages/index.json` 和第一版玩家。兩份舊版資料也要保留封裝與解壓目錄。另備 [跨平台回放](../../scripts/m20_save_replay.py) 所需的移門舊存檔，位於 `--sessions` 指定位置的 `compare/v1` 或 `v1`。
4. 兩端需要 Python 3.11 以上。Windows 需要 PowerShell 7、CDB x64、D3D12 偵錯層及硬體 DXR。WSL 需要 strace、WSLg 和 Python Tk。兩端都需要 Blender 和原生玩家圖形執行環境。Windows 工具相對於專案根目錄，Linux 工具填當地路徑。兩端共用的候選、索引與舊存檔路徑都放在專案內。
5. 若編輯器支援即時連線，先用原封的 [editor-stream 測試](../../scripts/m20_editor_stream.py) 產生 `evidence/editor-stream-windows.json` 及 `evidence/editor-stream-linux.json`。在彙整時明確加上 `--require-editor-streams`，防止兩端打包都漏掉專服卻被當成早期版本。即使未指定，只要任一編輯器包含內嵌專服，彙整器就會核對兩份報告。

連線檢查包括平台正確、編輯器內的專服與獨立專服逐位元相同、六欄交握符合索引、玩家和觀眾都收到第 1 至 3 步。末步由客戶端套用、權威及重同步讀回的三個摘要必須相同，並驗證正常關閉。原有 38 份證據條件全部保留，加入兩端即時連線報告共 40 份。

## 同源中斷工具

若本次正式安裝器由隔離快照重建，使用 [m20_qa_fault_build.py](../../scripts/m20_qa_fault_build.py) 在快照以外另建測試版。以下兩個目錄以專案根為基準，將 `example` 換成對應的建置名稱。正式建置必須先完成兩端的 `support` 紀錄，才可核對兩者。範例中前兩道命令各產生新建置，最後兩道只核對來源、配置、編譯器、執行檔及能力表。每道命令失敗時均應先查明原因。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$build = '.runtime/m20/example-build'
$fault = '.runtime/m20/example-fault'
$src = "$build/source/game/release/install"
python -B scripts/m20_qa_fault_build.py $src "$build/windows-install" "$fault/windows-install"
wsl -d Ubuntu --exec python3 -B scripts/m20_qa_fault_build.py $src "$build/linux-install" "$fault/linux-install"
python -B scripts/m20_qa_fault_build.py $src "$build/windows-install" "$fault/windows-install" --verify-production
wsl -d Ubuntu --exec python3 -B scripts/m20_qa_fault_build.py $src "$build/linux-install" "$fault/linux-install" --verify-production
```

各平台的 `report.json` 記錄測試版實測能力，`production.json` 記錄與正式版的核對。下方 `fault_sha256` 取自已核可的 `production.json` 同名欄位。正式工具的 `test_build` 必須為 false，測試工具必須為 true。

## 工具設定

將下列結構存成專屬的本機 JSON。把範例路徑和摘要換成實際核可的檔案。中斷工具使用與正式安裝器同來源、啟用故障注入的獨立建置，不能將測試版放入交付產品。Linux 系統已安裝 strace 可省略 `trace_tool` 和 `trace_lib`，Windows CDB 已在 PATH 則可省略 `trace_tool`。

```json
{
  "windows": {
    "blender": ".runtime/blender/blender.exe",
    "trace_tool": ".runtime/m20/trace-tools/amd64/cdb.exe",
    "fault_tool": ".runtime/m20/example-fault/windows-install/b3d-install.exe",
    "fault_sha256": "<Windows 測試版 SHA-256>"
  },
  "linux": {
    "blender": "/opt/blender/blender",
    "trace_tool": ".runtime/m20/trace-tools/usr/bin/strace",
    "trace_lib": "<Linux 專案根目錄絕對路徑>/.runtime/m20/trace-tools/usr/lib/x86_64-linux-gnu",
    "fault_tool": ".runtime/m20/example-fault/linux-install/b3d-install",
    "fault_sha256": "<Linux 測試版 SHA-256>"
  }
}
```

## 從 Windows 執行

以下環境變數由管理者依驗收的版本與工具設定提供。`--plan` 只列出命令，沒有啟動產品或判定通過。確認路徑後再執行下一行實測。圖形測試會開啟視窗，建議避開獨佔計時工作。選擇尚未存在的輸出檔名。

```powershell
$qa = @(
  $env:B3D_QA_CANDIDATE,
  '--index-sha256', $env:B3D_QA_INDEX_PIN,
  '--previous-index', $env:B3D_QA_PREVIOUS_INDEX,
  '--previous-sha256', $env:B3D_QA_PREVIOUS_PIN,
  '--migration-index', '.runtime/m20/graphics/packages/index.json',
  '--migration-sha256', 'e45935761d59e85402832d5f252f8f47995887fa6fdf83f8734e7f8e4972f812',
  '--sessions', '.runtime/m20/save',
  '--distro', 'Ubuntu',
  '--tools', $env:B3D_QA_TOOLS,
  '--output', $env:B3D_QA_REPORT
)
python -X utf8 -B scripts/m20_qa.py @qa --plan
python -X utf8 -B scripts/m20_qa.py @qa
```

## 分段執行與復核

可在上例後面加上 `--steps` 和一個或多個階段名稱。各階段都有獨立驗收資料。安裝使用獨立暫存根，可與其餘案例並行。圖形階段依命令順序執行。先後核對八包及解壓後的檔案清單，原始執行命令、輸出、退出碼與耗時保留在候選的 `qa-runs/<時間戳>/`。

| 階段 | 執行內容 |
|---|---|
| [install](../../scripts/m20_qa_install.py) | 雙平台安裝、跨格式存檔、前版升級、回退、移除及中斷復原 |
| [author](../../scripts/m20_qa_author.py) | 兩端原封編輯器的 Blender 烘焙與 Windows 編輯器 DXR 查詢 |
| [edit](../../scripts/m20_qa_edit.py) | 路燈修改和讀回、門位調整、雙向跨平台重播 |
| [trace](M20_TRACE.md) | Windows CDB 與 WSL strace 的載入、存讀檔、兩世界及逐後端追蹤 |
| [host](../../scripts/m20_qa_host.py) | 每端完整離線、專服單獨執行、錯誤索引與損壞封裝拒絕 |
| [route](../../scripts/m20_qa_route.py) | 原生玩家圖形任務、重開及兩條路線的跨平台存檔回放 |
| [report](../../scripts/m20_preview_report.py) | 呼叫既有完整彙整器，啟用 `delivery`、`authoring` 與前版索引比對，任何必要報告缺件都不產生成功摘要 |

若已執行過部分流程，請先核對候選目錄和失敗紀錄。安裝及離線主機可重新檢查並沿用通過的個別結果。其他已有輸出需保留，重新實測請用另一個全新驗收目錄。只重驗保留的完整結果可用 `--steps report`，此時僅需候選、候選索引摘要、前版索引與摘要及全新的 `--output`。舊證據不會因重新核對而被修改。

本機彙整不涵蓋獨立乾淨作業系統、指定效能機、不同實體主機間的網路或正式發行簽署。玩家端日光陰影、專服效能與跨版本交接仍需各自的獨立報告。
