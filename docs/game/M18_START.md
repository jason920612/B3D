# M18 遊戲編輯器操作與驗收

Windows x64 原始碼版提供兩個實際圖形入口。獨立程式使用原生啟動器和 Tk，Blender 入口有內嵌操作面板及可同步選取的附屬視窗。兩者透過相同的 CLI 讀取目錄、發送動作。遊戲宿主與玩家不載入 Tk 或 Blender。完整三入口對等仍待驗收。

## 第一次開啟

解壓可攜包後雙擊 `b3d-editor.exe`。按「建立燈塔範例」並選擇父目錄，建立獨立的燈塔工作空間。也可以瀏覽資料夾、填入世界 ID 後開啟既有專案。亦可執行 `b3d-editor.exe sample --workspace .\first-light --json`。範例只接受新路徑，世界 ID 為 `lighthouse`。

原始碼版可執行 `python game/editor/launcher.py sample --workspace .\first-light --json`。內附 [glTF 燈塔](../../game/editor/sample.gltf) 有 23 個可選節點。搜尋 `door`，將局部位置第一個數字改為 0.25，加入草稿後比較並提交，再試一次撤銷。可用 `python scripts/m18_sample.py .\another.gltf` 重建範例。這是編輯用模型，不含互動腳本。

更多操作見[獨立視窗](M18_DESKTOP.md)、[Blender 遊戲面板](M18_BLENDER.md)及[專用工具](M18_WIDGETS.md)。

新版啟動器另提供[港口路燈](M18_LAMP.md)。可修改點光源的位置、燈罩色和光強，重建後在港口查看地面照明，再從另一個 CLI 核對來源及試玩版本。

## 開啟既有專案

在根目錄執行。範例假設已建立工作空間，且已匯入 harbor 和 orchard 的可編輯來源。沒有來源時可先進入空白工作區，再用「資產」匯入。

```powershell
$ws = '.\coast'
.\b3d.cmd game editor open harbor orchard --surface standalone --panel level --workspace $ws --json
.\b3d.cmd game editor open harbor --surface blender --panel gameplay --workspace $ws --json
.\b3d.cmd game editor actions --panel gameplay --workspace $ws --json
.\b3d.cmd game editor scene harbor orchard --workspace $ws --json
```

指定 Blender 可用 `--blender`。預設依序找 PATH 和專案本地建置。提供 `--blend-file` 時先複製到新工作目錄，原始檔保留。若提供的來源使用相對貼圖路徑，副本可能缺失外部資產，須另核對來源依賴。M8 已連線外掛會透過 `game.editor.attach` 取得私人階段，不重啟 Blender。獨立編輯器使用安裝了 Tk 的 Python 3.11；需要原生渲染、試玩或物理時還須建置對應模組。

每個世界有自己的 `editor_session_id` 和 `working_copy`。使用世界分頁切換，選取資源後編輯欄位。草稿與共享來源分離。規劃後可檢視變更，再提交或另行處理衝突。多世界一批規劃須用 `game.editor.scene` 頂層的 `revision`，個別世界用該項 `revision`，重新編譯的 `sources[].revision` 則取 `asset_revision`。資源掛載、提案和撤銷規則見 [來源同步](M18_SYNC.md)。視口、筆刷、圖與時間軸見 [操作說明](M18_WIDGETS.md)。

## 找回草稿

```powershell
.\b3d.cmd game editor history harbor --workspace $ws --limit 20 --json
.\b3d.cmd game editor inspect <editor_session_id> --workspace $ws --json
.\b3d.cmd game editor recover <editor_session_id> --checkpoint-id <checkpoint_id> --surface standalone --workspace $ws --json
```

請將尖括號換成前一步的實際 ID。省略 `--surface` 只建立新副本，不開啟視窗。檢查點保留原基準、草稿、選取、事件游標、待確認請求與已知任務。若 `requires_revalidation` 為真，先核對 `current_revision`、`missing` 和現有來源，再重新規劃。恢復不發布變更。未確認的拖曳沒有復原保證。請求和回覆保留在開啟結果 `config.journal` 內的 JSONL，含使用者提交的資料，分享證據前應先確認內容。寫入任務已受理時由 `task get` 查詢，重送須沿用原冪等鍵。

## 獨立啟動器與封裝

```powershell
.\scripts\build_game.ps1 -BuildDir .runtime/m18/build -Modules editor -Target b3d-editor -Headless
.\.runtime\m18\build\b3d-editor.exe schema game.editor.plan --json
.\.runtime\m18\build\b3d-editor.exe open --workspace $ws --world harbor --world orchard --panel level
python scripts/package_m18.py --build .runtime/m18/build --runtime .runtime/game/build/b3d-game.exe
```

封裝工具把私有 Python、Tk、工作空間 CLI 和編輯器放入新的 `editor-dist`。以 `--output` 指定另一個新路徑。省略 `--runtime` 僅封裝來源編輯能力。Linux 腳本依賴主機 Python 3 與 Tk，尚須另驗圖形環境和遊戲宿主。任一平台的發行還需要 M20 核對外部資源、執行檔及授權清單。

## 驗收紀錄

| 案例 | 已執行或可重現的檢查 | 尚須驗證 |
|---|---|---|
| A01 | 從[每面板一例](M18_PANEL_TRACE.json)擴至[完整目錄](M18_MATRIX.md)。三入口皆執行並重讀 132 個動作、244 種面板配對 | 使用 Breakwater 宿主及分組記錄的編輯器版本。[Harborlight 原封 Windows 編輯器](M18_HARBORLIGHT.md)另驗 5 項動作，未重跑全部 126 項 |
| A02 | `scripts/check_m18_door.py` 用獨立修正版的封裝 Python、Tk、M8 與 M10。實際改門、編譯及試玩，關閉視窗後另一個 CLI 續接，開門步由 2530 改為 2543。缺 Blender 時仍可驗證兩包 | 使用隔離 PATH 和指定不存在的 Blender，未在無 Blender 裸機重算節點 |
| A03 | `scripts/check_m18_sync_gui.py` 實測 Blender、獨立視窗、CLI 與同世界兩個無視窗實例。門基準 2，Blender 提出 1.5，獨立視窗提出 3，解決、撤銷與重做後為 3。另一城燈光 80，門維持 2 | 已驗上述雙城流程 |
| A04 | [試玩擷取與回寫](M18_WRITEBACK.md)驗證跟隨更新、固定實例、碰撞另開、編譯失敗不換包。玩家實際抬門後只提交門的位置，另一個 CLI 重讀、重建並核對碰撞殼 | 已驗 D3D12 離屏畫面，尚未量測實體螢幕的顯示時序 |
| A05 | Tk 實際拖曳放開後確認落盤，強制關閉。另一提交成功後找回草稿並核對遠端原值。另驗證重送與游標重新同步 | 真實網路中斷與磁碟不足 |
| A06 | 十萬筆合成來源、雙視口、26 次背景編譯，200 次選取及拖曳 p95 各為 52.268、4.345 ms | G1 指定硬體與正式專案 |
| A07 | 桌面測試涵蓋鍵盤合成事件與程式內 100%、150%、200% 縮放 | 系統縮放、跨螢幕、拔除實體顯示器與人工無障礙檢查 |

### 將編輯結果帶入真實開門任務

此案例採用 [M10 任務門模型](../../game/editor/tower_door.gltf)。節點 `tower_door` 的網格原點是門板中心，初始世界座標 (605, 32, 1.8) m。它和首次開啟的燈塔示範模型是分開的資產。在獨立工作區用「資產」匯入這個 glTF，編譯並試玩。回到「關卡」選取該門，把第一個座標改成 606，規劃、提交後重新編譯並另開一局。

可用下列命令重現。指定包含任務門連動修改的宿主。若目錄已有套件或紀錄，改用新路徑。

```powershell
python scripts/package_m18.py --build .runtime/m18/build --runtime .runtime/m10/door/b3d-game.exe --output .runtime/m18/door-package-new
python scripts/check_m18_door.py .runtime/m18/door-package-new --output .runtime/m18/door-check-new
```

[對照結果](M18_DOOR_TRACE.json) 中，`ebdf20b4` 原候選的兩局都在 tick 2530 開門。加入任務門連動的獨立建置 `b7c8da24` 分別在 tick 2530 和 2543 開門，於 tick 5207 與 5205 返回港口。兩局固定種子 42，使用相同自主玩家策略，並非逐步強制相同輸入。驗收腳本在圖形程序中操作真實 Tk 工作區，啟動無視窗試玩，待圖形程序結束後由獨立 CLI 續接。指定缺少的 Blender 要求反向匯出得到 `MISSING_DEPENDENCY`，舊包與新包均通過回讀核驗。此修正未回寫原候選。

### M20 tide 離線包複驗

候選 `d3ff537e` 在 Windows 與同機 Ubuntu WSLg 上分別從解壓後的編輯器調整任務門。兩端將 X 座標從 605 m 改成 606 m 後，成功開門由第 2,530 步延至第 2,543 步，返港由第 5,207 步變成第 5,205 步。四份追蹤均由另一平台的玩家程式重播，各自的終態摘要與來源一致，獎勵各發放一次。

兩端獨立試玩的動作和事件逐步一致。排除實例和編譯包識別後，觀察值僅有三步的 `marker.bearing` 不同，最大絕對差為 `4.440892098500626e-16`。原始紀錄見 `.runtime/m20/tide/` 下的 `door-edit/report.json`、`door-linux-wslg/report.json` 及 `door-cross/report.json`。同批[路燈驗收](M18_LAMP.md)另核對修改前後的照度。

### M20 beacon 離線包複驗

候選 `17b4d51a` 在同一台電腦的 Windows 與 Ubuntu WSLg 各自透過 Tk 編輯任務門。將門的 X 座標由 605 m 改為 606 m，兩端開門時間均從第 2530 步延至第 2543 步，返港從第 5207 步改為第 5205 步。四份追蹤交由另一平台的試玩程式重播，[四次終點摘要](M18_BEACON_DOOR_TRACE.json)均與各自來源相符。

兩端獨立試玩的實例、編譯包、工作空間與追蹤識別各異。步號、動作與事件逐步一致，方向提示 `marker.bearing` 在原版第 2509 步及修改版兩步有浮點差異，最大絕對差為 `4.440892098500626e-16`。完整報告位於 `.runtime/m20/beacon/` 下的 `door-edit/report.json`、`door-linux-wslg/report.json` 和 `door-cross/report.json`。

另見[港口路燈的編輯、試玩與 CLI 讀回](M18_LAMP.md)。兩組測試後重新核對 editor 清單，Windows 2174 個檔案與 Linux 191 個檔案的 SHA-256 全數相符。

### M20 harbor 離線包複驗

候選 `67d3b968` 在 Windows 與 WSLg Ubuntu 以解壓後的 editor 實測。每端六次 Tk 動作均成功。門從 (605, 32, 1.8) m 移至 (606, 32, 1.8) m，兩平台開門時間由第 2530 步延至 2543 步，返港由第 5207 步改為 5205 步。兩個工作空間分別建立，實例、編譯包摘要、追蹤檔及工作空間 ID 各自獨立。

兩端各產生兩份完整試玩追蹤。以另一平台的 player 逐一重播，四次返港都只獲得一次獎勵，終點摘要與各自的來源完全相同。兩端獨立自主試玩時，步號、動作及事件亦逐步一致。觀察值排除實例與包識別後，只有方向提示 `marker.bearing` 出現三步浮差，最大絕對差 `4.440892098500626e-16`。這輪是同一台電腦內的 Windows 與 Linux 跨系統重播。

下列路徑相對於 `.runtime/m20/harbor/`。

| 工作 | 報告 |
|---|---|
| Windows 及 Linux 的任務門編輯 | `door-edit/report.json`、`door-linux-wslg/report.json` |
| 雙向重播、摘要及自主軌跡差異 | `door-cross/report.json`、`door-cross/differences-605.json`、`door-cross/differences-606.json` |
| 兩平台的路燈、屬性值與地面受光 | [路燈操作及證據](M18_LAMP.md) |

重現時使用新的測試根目錄，保留同樣的 `離線 測試/<平台>/editor` 和 `離線 測試/<平台>/player` 結構。依下方兩平台指令將結果分別寫至 `door-edit` 與 `door-linux-wslg`。最後從 Windows 執行 `python -B scripts/m18_door_cross.py <測試根目錄>`，在新建的 `door-cross` 下查閱四份重播結果。

### M20 native 離線包複驗

直接從 `.runtime/m20/native/離線 測試` 下的兩份編輯器取得程式與 `tower_door.gltf`。各平台實際顯示 Tk 視窗，透過控制項完成六次操作，先編譯與啟動原版，再規劃、提交移門，重新編譯並另開一局。圖形程序關閉後，每局由外部 CLI 查詢門位置、推進無視窗試玩、驗證編譯包並停止。兩個平台都從 (605, 32, 1.8) m 移至 (606, 32, 1.8) m，成功開門由第 2530 步變成第 2543 步，返港由第 5207 步變成第 5205 步。Windows 另驗證缺少指定 Blender 時回覆 `MISSING_DEPENDENCY`。

下表路徑相對於 `.runtime/m20/native/`。報告旁的 `gui.jsonl` 和 `cli.jsonl` 保存實際操作。兩份宿主摘要均已與解壓包核對。

| 平台 | 報告 | 宿主 SHA-256 |
|---|---|---|
| Windows x64，包內 Python 與 Tk | `door-edit/report.json` | `9a2e042781c5f1e1c07040cebe891a91996d8f47ed539a75b0d7846a44c47204` |
| Linux x64，Ubuntu WSLg、系統 Python 3.14 與獨立解出的 Tk | `door-linux-wslg/report.json` | `33098b663ee2d08632a9196a746da733425634d48f3d472d99271e120ada66a4` |

重現時選擇新的輸出路徑。Windows 在專案根執行以下命令。

```powershell
python -B scripts/check_m18_door.py ".runtime/m20/native/離線 測試/windows-x64/editor" --output .runtime/m20/native/door-win-new
```

Linux 從 WSLg 內的 Bash 於專案根執行。若系統已裝好 Tk，直接執行最後一行即可。以下變數使用本機既有 Tk 目錄。遊戲副本位於 Linux 暫存檔案系統，原包免寫入。

```bash
tk="$HOME/.cache/b3d-development/m20tk/usr"
export PYTHONPATH="$tk/lib/python3.14:$tk/lib/python3.14/lib-dynload"
export LD_LIBRARY_PATH="$tk/lib/x86_64-linux-gnu"
export TCL_LIBRARY="$tk/share/tcltk/tcl8.6"
export TK_LIBRARY="$tk/share/tcltk/tk8.6"
python3 -B scripts/m20_door_linux.py ".runtime/m20/native/離線 測試/linux-x64/editor" --output .runtime/m20/native/door-linux-new
```

### 三入口對照

[全目錄逐項驗收](M18_MATRIX.md)分開核對兩個圖形入口的可見動作、三個入口的實際執行及重新讀取。以下指令保留較小的 18 面板代表案例集。

```powershell
python scripts/check_m18_panels.py .runtime/m18/new-panels --blender .runtime/blender/blender.exe
```

輸出資料夾必須尚不存在。先建立固定基準及三份獨立副本，再由 CLI 驗證器、Tk 控制項與 Blender 4.5.18 的面板運算子分別執行。CLI 使用命令列解析器及標準輸入，兩個視窗採合成操作。檢查前後記錄宿主與動作目錄摘要，版本改變時不計為同輪。輸出包含 `cases.json`、`cli.json`、`standalone.json`、`probe/trace.json`、`report.json` 及 `parity.json`。

代表案例包含讀取專案與資產、移門與改父級規劃、道路與人口重建預估、材質編譯、光度驗證、物理與特效配置、動作片段編譯、過場切到特寫、維修圖預覽、UI 樹讀取、音訊預覽、導航建置、試玩單步及執行統計。持久任務重讀 `task.get`；其他案例重新查詢世界、UI、特效版本、鏡頭軌或執行狀態。比較時忽略壁鐘耗時，將任務、提案與工作者等產生的識別碼按引用關係正規化。精確投影欄位見[對照腳本](../../scripts/m18_compare.py)。例如特效只比對實例和配置版本，介面只比對 UI 樹。重讀計畫與編譯任務不能證明所有圖形編輯與回寫流程均完成。

`game.editor.parity` 將分支資料下 `editor/evidence/*.json` 與目前完整動作目錄逐一核對。每筆需有 `surface`、`case_id`、`panel`、`world_id`、`revision`、動作目錄摘要 `catalog`、`operation`、實際操作記錄 `interaction`、完整 `request` 及 `response`、獨立重讀封包 `reading`、標準化來源 `semantic` 及重新讀取的 `reopened`。三方必須具相同案例集合、版本和語意。未執行的動作保留在 `unexecuted`，僅要求部分面板時，即使 `selection_complete` 為真也不會回報全目錄 `complete`。原始 JSONL 不會自動計為通過，證據來源與標準化內容仍需人工覆核。
