# M10 玩家控制與畫面提示

## 操作

在獨立視窗中用滑鼠轉向。引導欄顯示地標、相對方向與距離。靠近目標並對準準星即可互動。按 Esc 暫停，選「設定」調整介面大小、字幕、靈敏度與上下反轉。選「背包」查看保險絲，選「任務」核對進度與獎勵。關閉視窗可結束遊戲。

| 情境 | 鍵鼠 | XInput 第 1 支控制器 |
|---|---|---|
| 步行／轉向 | WASD／滑鼠 | 左／右搖桿 |
| 跳躍／車輛煞車 | 空白鍵 | A |
| 交談、開門、取物、上下車、修理 | E | X |
| 車輛前進／後退／轉向 | W／S／A、D | RT／LT／左搖桿 |
| 暫停／恢復 | Esc | Start |
| 上下選擇／確認／返回 | ↑↓ 或 WS／Enter 或 E／C | 十字鍵上下／A 或 X／B |
| 背包、任務、設定 | I、Q、O | 十字鍵左、右、Back |
| 中斷維修／重試 | C／R | B／Y |

重綁時在遊戲執行檔旁建立 UTF-8 的 `controls.json`，大小上限 16 KiB，重新啟動生效。以下將跳躍改為 F 並對調控制器的 A、X。未指定的按鍵沿用預設。鍵盤採 Windows 虛擬鍵碼，控制器採單一 XInput 按鈕位元。重複佔用同一按鈕會收到 `INVALID_ARGUMENT`。滑鼠靈敏度範圍為 (0, 0.1] 弧度／單位，搖桿死區範圍為 [0, 1)。

~~~json
{
  "keys": {"jump": 70},
  "buttons": {"jump": 16384, "interact": 4096},
  "mouse_sensitivity": 0.0025,
  "deadzone": 0.18
}
~~~

鍵盤可設定 `forward`、`backward`、`left`、`right`、`confirm`。鍵盤和控制器均可設定 `interact`、`jump`、`pause`、`retry`、`cancel`、`previous`、`next`、`inventory`、`quest`、`settings`。控制器的跳躍與互動鍵也可在選單確認。

## CLI 與排程

同一實例的玩家槽為 `p1`。以本機身分綁定 `game.player.bind`，參數範例如下。

~~~json
{"player_id":"p1","controller":"cli","until_tick":36000}
~~~

`controller` 可為 `cli`、`device`、`bot`、`replay`。同一授權身分接手既有控制需明示 `handoff:true`，接手將撤銷尚未執行的封包，序號沿用回傳的 `next_input_seq`。主機在本機工作區使用同一授權身分，無法藉此區分同一帳戶的多個終端。控制期限包含最後一步。外部來源僅能提交已授權玩家的輸入。

以 `game.player.observe` 查詢 `tick`、`ui.context`、`ui.buttons` 和 `ui.nodes`。對尚未推進的實例，以下 `game.input.submit` 封包會在第 1 步前進並跳躍。

~~~json
{"player_id":"p1","input_seq":1,"target_tick":1,"actions":[{"action":"move","value":[0,1]},{"action":"jump","value":true}]}
~~~

- 可用範圍從目前步的下一步至往後 120 步，且不能超過控制期限。每步只接受一包。收到相同序號與內容回傳原收據，內容不同回 `IDEMPOTENCY_CONFLICT`。以 `game.player.observe` 的 `input_seq` 查詢原始封包、排程、採用的動作與拒絕原因。
- 每步輸入重新取樣。沒有封包時視為釋放。按住 `jump` 或 `interact` 只觸發第一次，兩次點按間須留一個釋放步。`move` 為右、前，長度至多 1。`look` 每軸最多 0.35 弧度。駕駛時 `drive` 正值往前，`steer` 正值左轉，`brake` 範圍 0 到 1。
- 使用 UI 時單獨送出一個動作，例如 `{"action":"ui","value":"accept"}`。可選項由觀測的 `ui.buttons` 決定。暫停或恢復時世界步數不增加，下一筆選單操作仍指向同一個未提交世界步，使用新的序號。技能 `repair` 需在步行時持有保險絲，最終判定由任務模組重新檢查。

## 驗證範圍

在專案根目錄以 PowerShell、MSVC 執行下列測試。測試使用模擬的 Win32 鍵盤訊息和離屏 GDI 點陣圖，請先讓控制器保持中立。測試涵蓋綁定、控制權交接、輸入重送、情境切換、按鍵短按、失焦、重綁、暫停與畫面準星。實體裝置、滑鼠轉向與完整路線仍需另作人工驗收。

~~~powershell
& .\scripts\build_m6.ps1 -EnvironmentOnly
New-Item -ItemType Directory -Force .runtime\m10-controls | Out-Null
Push-Location .runtime\m10-controls
cl.exe /nologo /std:c++latest /utf-8 /EHsc /permissive- /Zc:__cplusplus /bigobj /DNOMINMAX /DWIN32_LEAN_AND_MEAN /DUNICODE /D_UNICODE /I../../game/src /I../../game/vendor ../../game/play/controls.cpp ../../game/play/hud.cpp ../../tests/test_m10_controls.cpp /Fe:test_m10_controls.exe
if ($LASTEXITCODE -eq 0) { .\test_m10_controls.exe }
Pop-Location
~~~
