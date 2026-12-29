# M14　跨區步行與單線橋預約

以 [M10 海島地圖](M10_ISLAND.md)和 M12 同源道路，在無視窗原生宿主上同時模擬多份實例。每次請求從起點建立獨立運動、票據和預約狀態，不寫回已儲存的試玩實例。輸出按目標順序排列。`workers` 控制同時處理幾個目標，預設 2、上限 16。島嶼來源固定種子 42。城市原有介面與 9,000 步上限不變。

## 執行

```powershell
./scripts/build_game.ps1 -Headless -Modules assets,physics,play,world,npc -Target b3d-game -Jobs 2
$exe = '.runtime/game/build/b3d-game.exe'
python -B scripts/check_m14_island.py --host $exe --out .runtime/m14/new-island
```

也能用 CLI 的 JSON 請求或原生 `b3d-game --root <私有目錄>` 逐行傳入以下封包。每次呼叫使用新的請求 ID。步行與單線橋的 `ticks` 是最大步數，介於 1 和 36,000。若步數不足，回覆含 `complete=false` 及最後一步資料。

### 雙世界自主步行

```json
{"protocol":"1.0","request_id":"coast-1","operation":"game.crowd.simulate","targets":["closed","normal"],"parameters":{"scenario":"island.walk","ticks":4200,"blocked_instances":["closed"],"restore_tick":90}}
```

兩個世界都從 x=252.5 m 走到 515.5 m。M12 將道路分成三個 256 m 的格，起點與目的地分屬第 0 和第 2 格。導航切出主車道與河道上的相鄰繞行車道。封路實例先撤下中間格的可用性，讓角色走到安全前綴。先前規劃的票據在第 20 步或恢復當步抵達，取較早者。已變動的封路版本和封路集合均須被識別。恢復格後重規劃，物理路障仍在原車道，只有開放的相鄰車道可過。另一實例維持原路線。

`trace` 每列依序保存步數、足底位置、M12 歸屬格、意圖速度、M9 實際位移、受阻位移及支撐實體。位移由 M10 角色控制器交給 M9 掃掠，所有位置均以公尺表示。每步以 M12 的 `normalize` 和 `cell_key` 判定唯一歸屬。這輪以已生成分格的可用集合控制延遲，未量測磁碟或網路讀取速度。實際串流請求另見 `game.nav.path` 的 `world_id` 模式。

### 島上雙向通行

```json
{"protocol":"1.0","request_id":"coast-2","operation":"game.crowd.simulate","targets":["river"],"parameters":{"scenario":"island.bridge","ticks":30000,"per_side":20,"fallen_tick":35,"clear_tick":435}}
```

M12 的橋梁道路位於第 1 格，河道中心 x=400 m。單線通行區沿 y=32 m 橫跨前後各 10 m。橋面沿用 M10 的 6 m 寬碰撞體，單線是通行政策，未縮窄島上的車道。每側 1 至 20 人排隊，預約人先併入中央，再橫跨河道。進入和離開計入膠囊半徑。每步用同一輪人物位置與方向仲裁，已入橋者即使超過 360 步租期也要等膠囊完全離開才讓出通道。預設第 35 步置入倒地角色碰撞體，第 435 步清除。可用 `steer_module` 選擇 `sample.v1` 或 `cautious.v1`。

`grants` 逐人記錄方向、起訖位置、排隊時間、取得預約、入橋及離橋的步數。未進橋便失去預約時會回報 `revoked_tick`。已通過者離開本次通行模擬。`sweeps` 是持有者接受 M9 角色控制步進的次數，不是底層所有幾何交會的次數。

## Windows 原生與 CLI 實測

[原生摘要](M14_ISLAND.json)保存以五模組組態建置的宿主 SHA-256、兩份原始回覆摘要、跨格時間與全部預約紀錄。[驗收腳本](../../scripts/check_m14_island.py)從原始回覆逐步重算位置差、受阻回饋、支撐、分格、預約互斥與起訖位置。另用 `python -B -m b3d execute --stdin --json` 在新工作空間發送相同參數，兩組 `result.items` 都與原生 CLI 逐欄一致。

| 案例 | 實測結果 |
|---|---|
| A02 封路 | 第 20 步拒用舊票據，於 255.5 m 處停等 44 步。第 97、3,967 步交接，經 y=31.5 m 的旁道，第 4,019 步到達 |
| A02 對照 | 無停等且維持直行，第 3,945 步到達 |
| A03 河道 | 第 19,821 步全數通過。持有者步進 19,820 次，400 步阻擋中有 74 步租期已過仍保留通行權。40 份預約的起訖區間均不重疊 |
| 反例 | 封路目標不存在、清除早於倒地、每側要求 21 人均回覆 `INVALID_ARGUMENT` |

本次是開發機上的無視窗模擬。未用這些數據主張達到即時部署預算。實際千人落點與回滾另見[居民落點驗收](M14_LANDING.md)。
