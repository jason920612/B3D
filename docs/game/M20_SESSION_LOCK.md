# M20-A06　不同模擬版本的場次鎖

本次使用 Seawall `489a94d4` 和 Headland `9a535727`。兩版網路契約有六個欄位，只有 `simulation_digest` 不同。既有實例不能直接換用另一版本的模擬。做法是將原群組設為排空，讓既有玩家繼續操作，在獨立資料根啟動另一版，將後續玩家導向新場次。[管理者交接指南](M20_HANDOVER.md)另有相容版本的檢查點移交與中斷復原流程。

## 重現方式

需要本機兩個候選目錄中的原始發行包、索引及既有 `channels.json`。從專案根目錄執行。Python 3.11 以上的[實測程式](../../scripts/m20_session_lock.py)先建立私有暫存副本，只啟動本平台的專服及玩家包內的原生客戶端。兩個平台使用不同輸出名稱。輸出路徑必須尚不存在。

```powershell
$old = 'd702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923'
$new = '8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975'
$pair = @('.runtime/m20/seawall/packages/index.json',$old,'.runtime/m20/headland/packages/index.json',$new)
python -B scripts/m20_session_lock.py @pair .runtime/m20/session-lock/repeat-win.json
wsl -d Ubuntu --exec python3 -B scripts/m20_session_lock.py @pair .runtime/m20/session-lock/repeat-linux.json
python -B scripts/m20_session_summary.py .runtime/m20/seawall $old .runtime/m20/headland $new .runtime/m20/session-lock/repeat-win.json .runtime/m20/session-lock/repeat-linux.json .runtime/m20/session-lock/repeat-summary.json
```

[只讀核對程式](../../scripts/m20_session_summary.py)重新核對索引、封裝、執行檔、伺服器指標、實際請求和回覆、兩版各自的預覽通道歷史。[摘要](M20_SESSION_LOCK.json)記錄來源雜湊與驗收範圍。原始命令包含測試機的本機路徑及已停止的臨時會話識別碼，保留在私有工作區。

## Seawall 到 Headland 的實測

Windows x64 與同一台電腦的 WSL2 Ubuntu x64 均執行 56 道指令。原始紀錄為 `.runtime/m20/session-lock/headland-win.json` 和 `headland-linux.json`。每個版本的專服各管兩個世界，分別為有玩家的 `island` 和空白對照組 `control`。

| 步驟 | 兩端結果 |
|---|---|
| 加入舊場次 | Headland 客戶端帶新版交握被拒。Seawall 客戶端成功加入並取得燈塔鑰匙 |
| 排空和切換 | 切換請求回傳 `REVISION_CONFLICT` 和 `Incompatible release handshake`。管理入口拒絕新加入並回傳 `WAIT_TIMEOUT`。舊服務保持排空狀態，程序識別碼、服務指標雜湊與原連線權威代次不變 |
| 兩群並存 | 舊連線繼續與守燈人互動。在另一目錄啟動 Headland，於第 0 步建立新連線。新版拒絕舊版交握及舊場次的連線識別碼。兩群各有不同的程序、連線及權威代次 |
| 互不干擾 | 舊場次第三筆輸入接受任務，確認新場次尚未移動。新場次第一筆輸入取得自己的鑰匙，舊場次狀態未變。停止舊群後新場次仍推進至第 2 步。結束時兩組各為 [3, 0]、[2, 0]，對照世界沒有玩家或狀態變化，兩個服務均釋放權威鎖 |

通道與場次分開核對。兩份發行各自在建置工作區產生的 `channels.json` 顯示，同代競爭只成功一次，重送勝方回覆相同，過期請求被拒。事件依次升到第 1、2、3 代，最後一次為回退。兩次競爭各自包含同工作區的另一候選。上述專服測試沒有修改任何通道，也沒有在同一通道內將 Seawall 升級為 Headland。服務代次在各自資料根均為 1，與通道代次分開計算。

這些紀錄只涵蓋本機回環、手動步進及管理入口。沒有跨機路由、進行中遊戲移轉、不相容檢查點載入、公開發布或穩定通道切換。直接存取專服私有資料根的操作者仍須遵守[管理入口的授權限制](M20_HANDOVER.md)。
