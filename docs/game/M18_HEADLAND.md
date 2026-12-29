# Headland 原封編輯器連線驗收

Windows x64 本機候選 `9a535727` 的原生編輯器與隨附 CLI 各列出 127 個動作。這次選取 [M18](M18_MATRIX.md) 的六個網路動作，透過 CLI、Tk 和 Blender 4.5.18 LTS 的 `play` 面板各執行一次，18 次操作均由獨立程序讀回。[逐項驗收紀錄](M18_HEADLAND_TRACE.json)保存封包、目錄、原生程式及三入口回覆摘要。

| 操作 | 實測結果 |
| --- | --- |
| `game.net.start` | 只設定本機隨機連接埠。預設海島六欄交握與發行索引相符，模擬摘要以 `eeadc21d` 開頭。 |
| `game.net.join` | 玩家 `alice` 完成基準同步。新程序帶同一連線識別讀回就緒與已結清序號。 |
| `game.net.step`、`game.net.inspect` | 進到第三步，查到一名玩家及一條連線。三個入口的可見世界狀態一致。 |
| `game.net.stop` | 各自排空，重讀持久任務核對回覆及回復點。 |
| `game.net.stream` | 另開一般海島，種子為 7。確認已訂閱後推進三步，每步接收的摘要都與伺服器一致。第三步可見狀態摘要以 `226dc632` 開頭，重取的完整快照與訂閱內容逐欄相同。 |

伺服器交握會納入世界名稱與種子。初測用開發案例的 `lighthouse` 和種子 7，三個入口互相一致，卻與索引的預設海島摘要不同。重驗時 `network` 組改用索引的預設值，另保留 `stream` 組的自訂種子。兩份獨立的負向案例分別改動串流請求的權威世代和重讀快照，產品均回報 `invalid_setup` 並撤銷該動作的通過結果。

## 重現

從可信來源另行取得索引摘要。請使用未占用的英數名稱，在有 Blender 與 Windows 桌面的開發機上執行。可帶 `--blender` 指定 Blender 路徑。

```powershell
python -B -X utf8 scripts/m18_headland.py .runtime/m20/headland/packages/index.json --sha256 8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975 --name headland01
```

[驗收腳本](../../scripts/m18_headland.py)將原包編輯器各自展開至 `.runtime/m18/headland01-network` 和 `.runtime/m18/headland01-stream`。兩份副本皆使用隨附 Python 3.11.9，Tk 與 Blender 在隔離桌面執行。獨立專服封包只供校驗。六次伺服器啟動均持有 Windows 程序控制代碼，核對實際映像路徑位於當次編輯器的 `.runtime/game/build/b3d-server.exe`，其檔案摘要與獨立專服相同。每次回覆的程序識別、權威世代和連接端點均一致，停服後端點消失且程序以 0 退出。兩份編輯器檔案樹在測試前後皆未改動。

此結果限同機回環連線與以上六個動作。其他平台、外部實機、延遲與大量訂閱另行驗收。
