# M10-A04 維修圖跨程序驗收

Windows 本機通過 31 筆原生 CLI 請求、兩次獨立 Tk 編輯器操作與兩次獨立播放器回放。[執行報告](M10_GRAPH_ROUNDTRIP.json) 保留執行檔與 DLL 的 SHA-256、拖曳座標、各版圖差異、來源行、完整失敗候選、最後發布圖及回放摘要。

## 重現

需要可顯示視窗的 Python 與 tkinter。指定同一建置中包含 `b3d-game.exe`、`b3d-island.exe`、`b3d_counter_v1.dll` 和 `b3d_counter_bad.dll` 的目錄。本次使用 `.runtime/merged-911/build`。

```powershell
python scripts/check_m10_graph_roundtrip.py --build .runtime/merged-911/build
```

[測試腳本](../../scripts/check_m10_graph_roundtrip.py) 每次建立新的 `.runtime/m10/roundtrip-*` 目錄。第一行印出本次位置，內有每次開圖的讀取結果、編輯器匯出的規劃、`protocol.jsonl` 請求與回覆、兩份逐步記錄和成功後產出的 `roundtrip.json`。可用 `game.play.run` 回覆的 `trace` 路徑再次執行 `b3d-island.exe --headless --replay <trace>`。實例 ID 每次重建，逐步記錄檔的雜湊只對應當次檔案。

## 實測結果

1. Tk 8.6.12 顯示實際編輯器，在畫布投遞按下、拖曳、放開事件。從 `verify.result` 拖至 `gate.condition`，確認拖曳時出現暫時連線，再按「匯出規劃」。僅替換存檔對話框的路徑選擇。CLI 套用後讀回，原先的 `has_fuse.result` 改由腳本輸出取代，布局未變。此時啟動舊版實例。
2. CLI 把 `repair.duration_ticks` 從 120 改成 150。另一個編輯器程序讀回完整圖，保留布局、註解、節點版本與連線。把 `gate` 從 `[500,170]` 拖到 `[522,187]`，重新發布後只有布局差異，語義摘要仍為 `1ec851b5…`。兩次往返均比對型別表與埠契約，`verify` 對應 `repair.lua` 第 1 行。
3. 提交以舊版規劃的 175 步候選得到 `REVISION_CONFLICT`。同一步循環得到 `INVALID_ARGUMENT`。Lua 指令、事件、記憶體、宿主呼叫四種超額分別得到 `RESOURCE_EXHAUSTED`，均指出測試腳本第 1 行。相同接線與權限下，`counter.v1` 規劃成功，`counter.bad` 回報 `CAPABILITY_UNAVAILABLE`，要求 ABI 主版 1、實際為 2。每次拒絕均核對候選並重讀完整發布結果。
4. 七次拒絕後才啟動新版實例並執行兩局。種子均為 42，兩局都點亮燈塔、返回且只領取一次獎勵。逐步記錄的初始圖分別符合各自鎖定版本，行數與模擬步數吻合。獨立播放器重播後，步數、摘要及除新建實例 ID 外的全部觀察欄位均一致。

| 實例 | 維修步數 | 完成步數 | 終態摘要前綴 |
| --- | ---: | ---: | --- |
| 改線後鎖定 | 120 | 5,207 | `df0387c4` |
| CLI 修改並移動節點後 | 150 | 5,237 | `75d5e98f` |

本次驗證涵蓋 Tk 畫布事件與按鈕回呼。未測實體滑鼠、人工操作易用性、乾淨機器安裝或任意第三方模組。
