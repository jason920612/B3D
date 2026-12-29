# Inlet 與 Estuary 的玩家 CLI 跨平台連線

**四組互通，兩組異版拒絕。** 測試從各版玩家包啟動 `b3d-client`，連往另一平台專服包的 `b3d-server`。兩版發行 ID 不同，同平台的客戶端與專服執行檔 SHA-256 各自完全一致。這項實測證明這兩版包裝中的 CLI 元件能配對。不同網路程式版本的一般相容性、圖形玩家 `b3d-player` 的連線，以及兩台實體主機的互通均未涵蓋。

| 玩家包與平台 | 專服包與平台 | 已套用輸入 | 玩家／專服最後步數 | 結果 |
|---|---|---:|---:|---|
| Estuary Linux | Inlet Windows | 3 | 3／3 | 接受任務 |
| Inlet Linux | Estuary Windows | 3 | 3／3 | 接受任務 |
| Estuary Windows | Inlet Linux | 3 | 3／3 | 接受任務 |
| Inlet Windows | Estuary Linux | 3 | 3／3 | 接受任務 |

## 驗證方式

同一台電腦的 Windows 與 WSL 各自只綁定 `127.0.0.1` 的臨時連接埠，沿用 [M15 測試橋接](../../scripts/cross_m15.py) 透過 WSL 標準輸入輸出傳遞遊戲訊息。每組使用新的暫存目錄，全程未接觸外部主機或正式發行通道。

1. 比對原包、封裝清單與實際執行檔的 SHA-256，核對 `handshake.json`、清單和索引中的網路設定。兩版共同使用協議 1.0、`island.si.v1`、60 Hz 及相同的動作、結構和模擬摘要。
2. 專服以 `profile=island`、`seed=1` 開啟 `island` 和 `control`。客戶端自行建立握手資料，加入並確認初始狀態。第 0 步送出兩次 `interact` 和一次 `ui=accept`，分別排入第 1、2、3 步。
3. 先將 `control` 推進 4 步，確認 `island` 仍在第 0 步且沒有狀態變化。再逐步推進 `island`，每步都從客戶端核對輸入序號、內容、裁定時間、`applied` 結果與專服步數。四組共 12 筆輸入均通過。
4. 專服記錄 `key_owner=inlet-test` 與 `quest.changed` 的 `accepted` 事件。對照世界維持第 4 步，狀態不變且沒有玩家。離開後 `island` 的連線數回到 0。

## 真實異版對照

在兩組 Inlet 專服驗收開始時，先用另一平台的 Causeway 原包客戶端加入。兩端都回傳 `REVISION_CONFLICT`，唯一差異為 `simulation_digest`。專服預期值以 `6353937a916ecd75` 開頭，收到的值以 `7a60580bd4bbdb18` 開頭，與 Causeway 封裝一致。測試沒有傳入自訂握手欄位。拒絕後專服仍在第 0 步，玩家與連線均為 0，兩個世界的狀態均未改變。隨後原專服接受 Estuary 客戶端並完成上述流程。

[完整量測記錄](M20_INLET_NETWORK.json) 收錄三版索引摘要、各平台執行檔摘要、逐步結果與兩次拒絕的實際差異。欄位 `windows-player` 與 `linux-player` 對應玩家包的 `b3d-client`。

## 重跑

使用有 WSL 和 Python 3.11 以上版本的 Windows 主機，在專案根目錄執行 [驗收腳本](../../scripts/check_m20_inlet_network.py)。`--root` 下的 `inlet`、`estuary`、`causeway` 各保留原始 `packages/index.json`、對應壓縮包和 `離線 測試/{windows-x64,linux-x64}/{player,server}/` 解壓目錄。Causeway 只需玩家包。輸出請選用新檔。

```powershell
python -X utf8 -B scripts/check_m20_inlet_network.py --root .runtime/m20 --inlet-index-sha256 4d8dd0b131da7ffb86b80f88c31d071e2e8a20abc0b599306d6f98f1079b3d60 --out .runtime/m20/inlet-network/recheck.json
```
