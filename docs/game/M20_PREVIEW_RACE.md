# M20-A06　兩程序切換與舊場次版本鎖

[原有預覽實驗](../../scripts/m20_candidate.py)的兩個請求由同一程序的執行緒發送。[場次鎖驗收](M20_SESSION_LOCK.md)另外驗證了不同模擬版本的伺服器。這次把兩項操作放進同一次實測，讓先登入的玩家在兩個程序競爭切換期間保持連線。

## 結果

| 實測 | Harborlight 程序 | Headland 程序 | 呼叫區間重疊 | 勝方 | 舊專服 PID | 新專服 PID |
|---|---:|---:|---:|---|---:|---:|
| [Windows x64](M20_PREVIEW_RACE_WINDOWS.json) | 49272 | 85832 | 1.250 秒 | Headland | 78120 | 79704 |
| [Ubuntu x64，WSL2](M20_PREVIEW_RACE_LINUX.json) | 2495166 | 2495167 | 0.821 秒 | Harborlight | 2495133 | 2495201 |

每輪使用全新的暫存工作空間，只有本機 `preview`。三份原封發行組的目標集合都是 `coast`，三組各自重新核對八包和實測清單。Causeway 的目標是 `coast`、`gate`、`lamp`，屬於另一個通道範圍，因此沒有拿它來競爭。測試沒有讀寫既有通道歷史、申請發行簽章或切換 `stable`。

1. 建立 Seawall `489a94d4` 的第 1 代預覽，啟動原封專服，讓原封客戶端加入並送出第 1 步輸入。
2. 以 `spawn` 建立兩個獨立 Python 程序。兩者和主程序到齊後同步放行，各自經正式命令分派呼叫 `game.release.promote`。兩份請求的預期版本和代次相同，候選與冪等鍵不同。表中重疊秒數取兩次呼叫起訖區間的交集，不能當作資料庫鎖定時間。
3. 每輪只增加一筆第 2 代事件。另一個程序收到 `REVISION_CONFLICT`，並取得相同的新指向。勝方的實際版本由排程決定。
4. 再啟動新程序，以勝方原參數和原冪等鍵重送。回覆摘要與事件完全相同，工作清單沒有增加。另以新冪等鍵重送敗方的過期請求，收到 `REVISION_CONFLICT`。兩次操作後的完整事件序列都只有第 1、2 代。
5. 第 1 步的狀態摘要在切換前後一致。舊場次在切換後接受第 2 步輸入，重送和過期拒絕後又接受第 3 步輸入，任務進入已接受狀態。四次觀察中，舊專服 PID、執行檔、發行組、服務資料、權威世代、連線和對照世界均未改變。勝方另開新場次，兩邊使用不同的專服程序及權威世代。新版本客戶端加入舊場次時，因模擬摘要不同而遭拒。

報告內的 `generation` 分別屬於預覽通道和伺服器服務目錄。通道升到第 2 代，舊場次仍鎖在其服務目錄第 1 代。新場次在另一個服務目錄啟動，由測試程式讀取實際勝方後明確啟動，不代表通道會自動重新派送連線。兩輪皆已停服並清理暫存工作空間。WSL2 與 Windows 共用實體機，這些資料只支持隔離的本機預覽驗收。

## 核對與重跑

只有倉庫時可先執行以下命令。它們核對已存的報告摘要、三份上游清單、程序時間交集、事件、重送和場次鎖的一致性，不重新啟動產品。公開報告省略使用者名稱、工作目錄和原始連線識別資料。

```powershell
python -B -X utf8 scripts/m20_preview_race.py docs/game/M20_PREVIEW_RACE_WINDOWS.json --check 52fb9a80692c1e74914d9d84dfbda96c3224ea45c240516bb35f88dd46fee0ba
python -B -X utf8 scripts/m20_preview_race.py docs/game/M20_PREVIEW_RACE_LINUX.json --check 57fc8b302937ee638b5e646fca207db90549db4377e5faa6c0aad0a91a870ef5
```

實際重跑需要在 `.runtime/m20/` 下保留 `seawall`、`harborlight` 與 `headland` 各自的完整原件，並具備本平台原封專服的執行環境。從倉庫根目錄選用未使用的輸出檔名。[實測程式](../../scripts/m20_preview_race.py)只接受報告路徑，工作空間由程式另建。每次程序識別碼、時間、任務編號和勝方皆可能不同。

```powershell
python -B -X utf8 scripts/m20_preview_race.py .runtime/m20/a06-new-win.json
wsl -d Ubuntu --exec python3 -B -X utf8 scripts/m20_preview_race.py .runtime/m20/a06-new-linux.json
```
