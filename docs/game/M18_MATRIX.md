# M18 三入口逐項驗收

獨立桌面與 Blender 面板從同一個 CLI 動作目錄產生。若一個動作同時登錄在四個面板，驗收會在四處各自選取並操作。判讀時先看 [同版彙整報告](M18_MATRIX_TRACE.json) 的 `summary` 與 `gaps`。

本次在 Windows 使用 Blender 4.5.18 LTS、Tk 與獨立 CLI，18 個面板登錄 132 個動作，244 個配對全部可選、可執行、可重讀。12 組共 245 個案例，`game.net.stop` 分別核對單一實例與兩個實例的排空。三個入口一共執行 735 次受測動作，各有獨立的重讀封包。

各組使用相同的 Breakwater Windows 原生宿主、相同的 CLI 動作目錄及分開的專案基準。實測期間在私人副本修正了 Blender 跨世界提案的面板繪製、網路移交缺少冪等鍵，以及連線和租約識別碼的來源核對。報告的 `groups[].sources` 逐組記錄編輯器來源摘要。此結果適用於上述開發與候選版本，成品封裝及其他平台另行驗收。

| 欄位 | 可觀察結果 |
| --- | --- |
| `registered_operations`、`registered_pairs` | 當次目錄的動作數、面板與動作配對數 |
| `cli_pairs`、`selected_pairs` | CLI 實際列出的配對數，以及 Tk 能在面板清單中定位、選取、開啟表單，且 Blender 實際繪製對應按鈕與表單的配對數 |
| `covered_operations` | 至少一組配對的三入口實作與重讀相符 |
| `passed_operations` | 該動作的每個登錄位置都完成三入口實測 |
| `passed_pairs` | 同一組基準的三份獨立副本實際執行、重讀與比對皆通過 |

## 重現方式

使用 Windows、Python 3.11 含 Tk、Blender 4.5.18、可執行的遊戲宿主與短路徑。各輸出資料夾必須是新目錄。以下命令以模擬與動畫為例。

```powershell
python -B -X utf8 scripts/m18_matrix.py cli catalog .runtime/m18/c01
python -B -X utf8 scripts/m18_surface.py .runtime/m18/c01 standalone --catalog-mode
python -B -X utf8 scripts/m18_surface.py .runtime/m18/c01 blender --catalog-mode
python -B -X utf8 scripts/m18_matrix.py cli sim .runtime/m18/s01
python -B -X utf8 scripts/m18_surface.py .runtime/m18/s01 standalone
python -B -X utf8 scripts/m18_surface.py .runtime/m18/s01 blender
python -B -X utf8 scripts/m18_matrix.py compare sim .runtime/m18/s01
python -B -X utf8 scripts/m18_summary.py .runtime/m18/c01 .runtime/m18/s01
```

每一組都在 `kit` 複製目前的 Python 實作和測試腳本，原生宿主預設取自 `.runtime/m20/breakwater/離線 測試/windows-x64/editor/.runtime/game/build`。可在 `cli` 步驟以 `--host` 指定其他包含宿主及相依檔的目錄，以 `--blender` 指定 Blender 執行檔。測試不更改已安裝的編輯器。目錄與原生宿主摘要會記錄於 `lock.json`。兩個 GUI 在新建的 Windows 隔離桌面執行，使用控制項及面板運算子，無需接管使用者的視窗。

將上例的 `sim` 依序換成下列分組並指定不同輸出目錄。最後把各組輸出目錄一併傳給 `m18_summary.py`。若資料不完整，仍會產生 `summary.json` 並以退出碼 1 表明未通過全目錄。各組保留自己的基準、版本與個案，同版只作覆蓋彙整，不會跨組拼接同一動作所需的三方證據。

若 Windows 尚有限制路徑長度，`editor` 組建議使用 `.runtime/e1` 這類短目錄。圖計畫以內容摘要組成檔名，副本的完整路徑可能超過系統限制。基準複製失敗時應使用另一個全新輸出目錄，避免沿用只有部分檔案的副本。

| 分組 | 額外條件與驗證範圍 |
| --- | --- |
| `sim` | 物理、特效、動畫、過場、導航、NPC 與群體。群體通行權透過下一刻的仲裁結果驗證 |
| `runtime` | 模組、執行階段、試玩、快照、玩家與輸入。模組切換計畫在實際套用後讀取切換紀錄 |
| `editor` | 匯入資產、世界、圖、編輯與 Blender 連線。用出廠設定建立私人樣本，另以分支製造可解決的衝突 |
| `open` | 由各入口實際開啟新的獨立編輯器，核對專用桌面、工作副本與子程序後請該視窗自行關閉 |
| `render` | 音訊、照明、渲染與材質。需 DXC 及圖形裝置。在 CLI 測試程序設定 `B3D_M18_EXTRA=1` 才執行私人烘焙與背景視窗 |
| `trial` | 離線連線記錄、試玩、研究讀寫與 SDK 預覽。SDK 需 Breakwater 的 Windows 安裝工具與 SDK 輸入 |
| `network` | 只在 `127.0.0.1:0` 開短期本機實例。監視程序會在逾時後核對端點與世代再排空，需同一發行包的伺服器 |
| `transfer` | 由各入口建立獨立玩家連線、實際離線，再以冪等鍵提交跨實例移交。核對來源與目的兩側的角色及移交記錄 |
| `watch`、`benchmark` | 每組在兩個本機實例各啟用 8 名訂閱者與 64 個動態物件。主動訂閱由被測入口提交，另外 15 名由隔離控制程序啟動。驗證六步快照與輸入消耗，不作效能門檻認證 |
| `revoke` | 啟動真實非同步試玩，從租約狀態取得當下的嘗試識別碼。撤銷後重新讀取，核對後繼嘗試唯一發布 |
| `research` | 需要 MSVC 及明確的本機研究授權。只可在審核固定候選後，於該組各入口測試程序設定 `B3D_M18_RESEARCH=1`。腳本逐一核對來源與候選摘要，在各自副本的 `preview` 驗證切換與回退 |

## 證據界線

每個動作都保留成功或失敗的原始請求與回覆。重讀透過另一次程序存取同一副本。持久任務預設查詢 `task.get`，逐欄核實任務、狀態與原回覆。其他操作使用領域查詢、重複讀取或後續可觀察動作。`m18.record` 及 `m18.revoke_record` 是測試腳本的唯讀取證步驟，用於研究補丁、計畫、島嶼試玩與撤銷任務，不屬於產品 CLI。

`network`、`transfer`、`watch`、`benchmark`、`revoke`、`open` 和 `research` 僅在 `.runtime/m18/` 下建立各自的全新資料夾。執行中的連線與租約無法共用預填值，測試會先由對應副本取得真實識別碼並保留 `setup` 來源封包。產品會核對工作區、目標、世代、來源回覆及實際請求的引用，僅對核實過的 `connection_id` 或 `attempt_id` 用來源語意比對。不同的輸入、未綁定識別碼、重複的請求或無效重讀都不計通過。

各組的 `scripts/m18_set_*.py` 定義投影欄位及對照規則。跨副本排除工作區絕對路徑、新識別碼、時鐘與量測值，保留計算結果或可核對的狀態。驗收針對指定輸入，不推論所有參數、場景、平台或效能都已通過。原始私人測試副本含路徑、日誌、連線識別及產物，公開報告只保留比對結果。

## M15 一般海島即時推送

[三入口實測](M18_STREAM.json)在 Windows 開發版完成。CLI、Tk 與 Blender 4.5.18 LTS 各接收三幀，最後的可見狀態摘要均以 `08501b28` 開頭，完整快照相同，三個專服均已排空。新目錄共 133 項動作、245 個配對，本次實測其中一個配對。

新版 `game.net.stream` 在 `play` 面板登錄。這次針對單一新增動作獨立驗收，不能直接累加至上方不同版本的矩陣。先將同版 Windows `b3d-game.exe`、`b3d-server.exe` 和 `b3d-client.exe` 放入 `.runtime/m18/host`。以下命令會分別啟動三個私人工作區及本機伺服器。

```powershell
python -B -X utf8 scripts/m18_matrix.py cli stream .runtime/m18/stream01 --host .runtime/m18/host
python -B -X utf8 scripts/m18_surface.py .runtime/m18/stream01 standalone
python -B -X utf8 scripts/m18_surface.py .runtime/m18/stream01 blender
python -B -X utf8 scripts/m18_matrix.py compare stream .runtime/m18/stream01
```

每個入口都用自己的 `game.net.join` 回覆綁定 `connection_id` 和 `authority_epoch`。伺服器確認已訂閱才前進三步。逐步比對接收次序與可見狀態摘要，然後用新程序呼叫 `game.net.inspect`，帶上同一連線及世代，以 `resync=true` 重取完整快照。末步的 `view` 與快照須逐欄相同。每份工作區的 `stream-steps.json` 記錄推進與排空。這個案例只驗證本機直接投遞，長時間網路延遲與預測修正另由 M15 驗收。
