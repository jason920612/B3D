# M10　重新點亮燈塔

要讓 Blender 改動只出現在指定的遊戲實例，請看[三局並行、港口路牌換色與回退](M10_SIGN.md)。

多人共用車輛請見[兩人同一步爭座與重試](M10_SEAT.md)。Foundry 和 Harborlight 尚未包含步行者重試時保留其他人駕駛權的修正。

![Windows D3D12 實機畫面，港口的守塔人向玩家揮手](../images/island-player.png)

遊戲以每秒 60 步推進。Windows 版以同一個原生執行檔提供鍵鼠、XInput、離線自主玩家和輸入重播。預設場景採[海島組裝程式](../../game/play/island.cpp)的常駐幾何與[任務規則](../../game/play/quest.cpp)。海面、公路、倉庫、車輛與燈塔由基本幾何生成，原始 Blender 檔保持不變。這份內建場景沒有從三份 M5 原件自動重建全部內容。

## 啟動與回放

新版 Windows 測試玩家可選用 [D3D12 即時日光陰影](M16_PLAYER_DXR.md)。請先透過 `--capabilities` 確認有 `--sun-shadows` 選項，原有離線預覽包沿用預設畫面。

在專案根目錄以 Windows x64 的 Visual Studio 2022 C++ 工具鏈、CMake、Ninja 和 M7 著色器工具鏈建置。遊戲執行時無須 Blender、Python 或網路。若只需要軟體光柵器及無視窗模式，建置時可另加 `-Headless` 略過 Vulkan 和 D3D12。

```powershell
.\scripts\build_game.ps1 -Modules assets,physics,play -Target b3d-island,b3d-game
$player = '.\.runtime\game\build\b3d-island.exe'
& $player --capabilities
& $player
```

面向守塔人按 E，選「接下維修」並確認。沿路用 WASD 移動、滑鼠轉向，空白鍵跳過黃黑障礙，按 E 開倉庫門、拾取保險絲、上車。W、S 控制前後，A、D 轉向，空白鍵煞車。穿過城市後停在塔前，按 E 下車，走上三級階梯，開門後面向配電盤按 E，維持兩秒。C 可中斷修理。Esc 打開暫停選單，R 回到安全檢查點。詳見[控制設定](M10_CONTROLS.md)。

直接啟動的單機遊戲可用 F5 快速存檔、F9 讀取。Windows 預設存放於 `%LOCALAPPDATA%\B3D\Island\island.save.2\quicksave.json`，Linux 放在 `$XDG_DATA_HOME/b3d/island/island.save.2/quicksave.json`，未設定時以 `~/.local/share` 為根。指定 `--save` 會改用該位置並在結束時存檔。讀檔建立獨立實例，保留任務與已領獎勵。記錄回放期間不接受 F9。由工作空間開啟的實例則使用 CLI 保存及還原。舊存檔可直接讀取，也可透過 `--migrate-save <舊檔> <新路徑>` 另存第 2 版。

用新的檔名保留每步動作、觀測、事件和摘要。省略 `--headless` 會開啟遊戲視窗。重播若遇到摘要不同，會在第一個差異回傳 `REPLAY_DIVERGED`。

```powershell
$trace = Join-Path $env:TEMP "$([guid]::NewGuid()).jsonl"
$save = "$trace.save.json"
& $player --headless --seed 42 --ticks 36000 --trace $trace --save $save
& $player --headless --load $save
& $player --headless --replay $trace
& $player --replay $trace
```

## 選擇繪圖後端與保存畫面

獨立視窗預設使用 `--backend auto`，依序嘗試建置內的 D3D12、Vulkan、軟體光柵器。指定 `d3d12` 或 `vulkan` 時若裝置不足，會回報錯誤。D3D12 與 Vulkan 由 M7 持有裝置、繪製三維物件並讀回顯示緩衝，天空及光暈由玩家端合成，再疊上同一份 HUD。Windows 由 Win32 顯示，Linux 由 SDL 顯示。此版會將 GPU 畫面傳回主記憶體，幀率受讀回成本影響。遊戲仍以固定步長執行，慢幀可以包含多個模擬步。

```powershell
$image = Join-Path $env:TEMP "$([guid]::NewGuid()).bmp"
& $player --backend vulkan --frames 3 --capture $image
& $player --backend d3d12 --replay $trace
& $player --backend software
```

`--frames N` 指定實繪幀數，`--capture` 在末幀保存含 HUD 的 BMP，不覆寫已存在的檔案。未指定幀數時取首幀。回放會走完整份輸入軌，不可限制幀數。命令回傳的 `renderer` 包含實際後端、裝置、畫面摘要、幀數與降級原因。無視窗模式完全不建立繪圖裝置，請勿同時指定截圖或繪圖後端。

Windows 玩家旁的 `shaders/` 需包含 `vs.dxil`、`ps.dxil`、`vs.spv`、`ps.spv`。Linux Vulkan 只需兩個 SPIR-V 檔。建置目錄的 `b3d-player-backends.txt` 每行列出一個編入的後端。檢查安裝包可用 `--capabilities`。

`--content <file>` 可指定另一份符合 [M8 資產格式](../../game/assets/INTERFACE.md)的 JSON，以同 ID 覆寫顯示幾何、材質或貼圖字典。此入口使用內建碰撞殼，軟體畫面以材質底色為主。M8 編譯包使用下方的 `manifest_digest` 入口。

[原生海島地圖](M10_ISLAND.md#來源和限制)已內嵌於新版開發建置。用 `--capabilities` 查看 `island.content_sha256`，缺少這個欄位的舊版預覽包仍使用舊地圖。要檢查個別網格或試用顯示層覆寫，可從專案根目錄另行[匯出 JSON](../../scripts/build_m10_island.py)。

```powershell
$content = Join-Path $env:TEMP "$([guid]::NewGuid()).json"
python scripts/build_m10_island.py --out $content
& $player --content $content
```

## 從 CLI 管理多份試玩

先以 `workspace init` 建立獨立工作空間。用 `game play start` 以世界為目標啟動，取結果內的 `instance_id` 指向該次試玩。下表為各命令的 `parameters` 範例。以 `examples` 查看 CLI 與協議 1.0 完整格式。

| 操作 | 參數 | 效果 |
|---|---|---|
| `game.play.start` | `{"mode":"headless","scenario_id":"island.relight","seed":42}` | 建新實例。可指定 `manifest_digest`。視窗模式可指定 `backend`，另可用 `manual:true` 等待外部推進 |
| `game.player.bind` | `{"player_id":"p1","controller":"cli","until_tick":600}` | 回傳下個輸入序號與可用時間窗。授權交接加 `handoff:true` |
| `game.input.submit` | `{"player_id":"p1","input_seq":1,"target_tick":1,"actions":[{"action":"interact","value":true}]}` | 排入第 1 步的互動 |
| `game.play.step` | `{"ticks":1,"expected_tick":0}` | 推進一個樣本。單機暫停時世界步數不變 |
| `game.player.observe` | `{"player_id":"p1","input_seq":1}` | 取得 `receipt`、`marker`、`target`、`ui`、任務與事件 |
| `game.play.run` | `{"ticks":36000,"trace":true}` | 在未綁定的新實例，或已交給 bot 的實例，自主完成來回路線。查看 `policy.status` 與 `trace` |
| `game.play.update` | `{"target_tick":60,"manifest_digest":"…"}` | 在指定步套用同世界的相容 M8 編譯包。送回原摘要可切回 |
| `game.play.save` | `{}` | 複製當前完整狀態，回傳 `snapshot_id` |
| `game.play.restore` | `{"mode":"headless"}` | 以存檔為目標分岔到新實例，保留輸入序號，撤銷外部控制 |
| `game.play.stop` | `{}` | 停止該實例，傳回最近事件及已記錄的回放位置。預設不寫回來源 |
| `game.play.entities` | `{"entity_ids":["tower_door"]}` | 編輯器擷取節點位置、矩陣和來源鍵。以 `island.bindings` 查地標，或指定 `road/span-25`、`city/west/homes/lot-01` 查碰撞殼 |

每個分支的試玩資料分別保存於宿主根目錄的 `play/`。實例使用獨立寫鎖，存檔、分岔及更新不修改原始資產。遊戲是單人模式，玩家槽為 `p1`。權限邊界沿用本機宿主，CLI 使用者共用該帳號身分。多使用者伺服器由 M15 處理。

## 驗收分工

- [自主玩家與路線稽核](M10_BOT.md)檢查往返、跨區、物品、冷卻與單次獎勵。
- [視覺圖與 Lua](M10_GRAPH.md)說明如何改動維修條件、版本鎖、配額及回復。
- [空間音訊](M10_AUDIO.md)列出混音、無聲及實體裝置的不同驗收方法。
- 原生測試 `test_m10_session` 檢查同世界隔離、暫停與恢復、讀檔撤銷綁定和序號延續。實體控制器、實機音訊及乾淨離線主機均須另測。

## 目前驗證紀錄

Windows x64 Release 的 `assets,physics,play` 組合通過六項 M10 CTest。以下命令使用新建的結果目錄或暫存檔，不修改 M5 原件。獨立玩家以 `--ticks` 限制自主玩家的總預算，預算耗盡未達目的地會以狀態碼 1 和 `policy.reason=tick_budget` 結束。若已指定 `--save`，仍保存最後一步。

```powershell
python scripts/check_m10_sessions.py --binary .runtime/m10/check/b3d-game.exe
python scripts/verify_m10_bot.py --binary .runtime/m10/check/b3d-island.exe --windowed-replay
python scripts/check_m10_quicksave.py --binary .runtime/m10/check/b3d-island.exe --content $content
```

- 本次 Windows 獨立玩家 SHA-256 為 `8ce5dca97c1743f100203662b394aba7faed43828b35c93dbbd7c159a8835d49`。從港口出發，於第 2、129、1288、2477、2566、2817、5207 步依序記錄七站。在第 2696 步中斷修理，重試後僅發一筆獎勵。無視窗及隱藏 Win32 視窗回放逐步吻合，最終摘要為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。本機報告位於 `.runtime/m10/bot/route-nli2yde2/report.json`。
- Windows 與 WSL Linux 的宿主均於第 2757 步保存維修進度，分岔讀檔並再推進 60 步後復電，重送互動未重發獎勵。封門情境依預期回報 `no_progress`。Windows 本機報告位於 `.runtime/m10/sessions/sessions-ze2_jw1e/report.json`。
- WSL Linux 以 SDL dummy 驅動全程重播，獨立存讀檔另驗證含中文和空格的路徑。M5 來源重建的 83 個節點在 Windows 獨立版通過無視窗試走，隱藏視窗以模擬 F5 和 F9 驗證另建實例。
- 尚未驗證人工鍵鼠與實體手把全程通關、實機音訊拔插、完整 M5 原生場景重建或全部後續模組同時啟用的表現。此處記錄限上述建置及環境。

## M20 雙後端增量驗收

Windows x64 的 `assets,physics,play` 候選於 NVIDIA GeForce RTX 4060 測試。獨立資料夾只放玩家程式與四份編譯後的著色器。兩種 API 均完成含 HUD 的 960×540 港口畫面，逐步回放完整 5,207 步後狀態與無視窗及第 2 版讀檔結果一致。D3D12 顯示 2,633 幀，Vulkan 顯示 1,521 幀，這些數值限於本次同機並行的隱藏視窗測試。舊版與新版美術資產的截圖不可直接比較。

測試執行檔摘要為 `8f6689dacdacd207059a8dedc8c73e025a12b4b49bd5cc27090412d8a09f726e`。報告、截圖與四份全程輸出位於 `.runtime/m10/frames/gpu-9n_rbczx/`。本次不包含人工操作手把、Linux 實體 GPU 或乾淨主機驗收。

更新守塔人與港景後另跑短軌驗證。從含空格與中文的隔離目錄移除所有著色器，`auto` 會記錄兩個 GPU 後端的失敗原因並切換至軟體光柵。裝回四份編譯產物後，D3D12 與 Vulkan 的第一張港口 BMP 摘要同為 `ab31b5c7209a432f564d7e0b0a4ba73fde4ddbd55588e935f24fa6d68225e89a`。畫面與報告位於 `.runtime/m10/frames/gpu-7sl2kw91/`。

```powershell
python scripts/check_m10_gpu.py --binary .runtime/m10/gpu/b3d-island.exe --full
```

## M20-A04 點光源試玩

編譯 [路燈範例](../../game/editor/street_lamp.gltf) 後以 `game.play.start` 指定清單，再用 `game.play.entities` 查詢 `street_lamp`。`light` 保留來源定義，`lighting` 回傳有效點光源的世界位置、RGB、燭光與 `ground_lux`。隱藏、強度為零或不支援的光源回傳 `lighting=null`。正強度純黑的點光源會被拒絕。同一畫面最多四盞啟用的點光源。更新光強或色彩可在指定 tick 切換清單，改變位置需要另開實例。

獨立玩家使用 `--content` 指定編譯後的場景 JSON。視窗與 `--headless` 皆回傳 `authored_lights` 及檔案的 `content_sha256`。檔案摘要與工作區的清單摘要涵蓋不同資料。`ground_lux` 只計算該燈正下方 z=0 朝上水平面的直接照度，燈高度 h 為正時為 I / max(h², 0.01)，單位 lx。預覽採 0.1 公尺近場限制，未計算陰影或間接反射。

```powershell
python scripts/check_m10_lamp.py .runtime/m10/gpu/b3d-island.exe --output .runtime/m10/lamp-win --backends software d3d12 vulkan
```

Windows 隔離建置驗證了 120 cd 暖光、320 cd 冷光及其各自關燈的畫面。以相同幾何、材質和相機切換光強，於 960×540 畫面 y=455 至 484，暖光 x=680 至 759、冷光 x=200 至 279 擷取地面，排除燈具、護欄及 HUD。D3D12 與 Vulkan 的 2,400 像素平均 RGB 增量同為暖光 [40.74, 23.75, 4.72]、冷光 [16.55, 62.50, 85.80]。軟體光柵的增量分別為 [41.73, 24.26, 4.27]、[16.09, 62.49, 85.73]。獨立玩家無視窗試玩回報正下方照度各為 17.75 lx 和 47.34 lx。本機報告位於 `.runtime/m10/lamp-win/lamp-yhag3sfr/report.json`。編輯器實際改動與另一個 CLI 讀回的紀錄位於 `.runtime/m18/new-lamp-win-run/report.json`。
