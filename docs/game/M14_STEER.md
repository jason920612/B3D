# M14 近距離避障與窄道

每個實例在一個 tick 送入一次完整近距離快照。原生入口為 `npc::steer`，CLI 操作為 `game.crowd.steer`。此操作會更新該實例的預約與停滯計數，回傳的水平速度仍須由玩法授權、交給 M9 掃掠。遊戲迴圈已執行的 tick 不要再送一次。

## 雙向橋第一輪參數

```json
{
  "tick": 1,
  "steer_module": "sample.v1",
  "neighbor_limit": 16,
  "lease_ticks": 180,
  "batch_limit": 2,
  "stall_window": 60,
  "agents": [
    {"entity_id":"a","position_m":[-2,0,0.8],"desired_mps":[2,0,0],
     "passage":{"id":"bridge","direction":1}},
    {"entity_id":"b","position_m":[2,1,0.8],"desired_mps":[-2,0,0],
     "passage":{"id":"bridge","direction":-1}}
  ]
}
```

兩人同時候位時 `a` 先取得 `granted`。下一輪以權威位置更新 `position_m`、`velocity_mps`。一進通道便送 `passage.inside=true`，確認離開時送同一通道的 `exited=true`、`inside=false`。占用者逾期仍保有通行權，未收到離開回報會持續封閉入口。未入場者逾期回到隊尾。依首次候位 tick、角色 ID 仲裁，雙向都有人時限制連續同向次數。閘門每次只放行一人。封鎖用 `blocked_passages`，也可送 `kind=fallen` 且標明正在通道內的障礙物。進入候位區前必須預留制動距離。

## 位置、預測與停步

以公尺、秒、60 Hz 計算。角色可設定 `radius_m`、`max_speed_mps`、`acceleration_mps2`、`turn_radps`，預設值為 0.3、4、12、6。外部的玩家、車輛及倒地角色分別使用 `kind=player|vehicle|fallen`，按實測速度預測。旋轉障礙用 `half_extents_m` 的水平外接圓保守包覆。兩者中心垂直距離超過 2 公尺時略過鄰居檢查，跨層與高車體仍以碰撞結果為準。

空間分桶後保留距離最近的鄰居，同距離以 ID 排序。回傳 `neighbors_truncated` 表示未參與預測的人數。候選包含直行、左右轉及制動，先限制轉速與加速度，再比較相對運動最小間距和路線偏差。所有候選完成後若未來兩步同時靠近並可能重疊，一併制動。制動受加速度上限約束，仍需物理掃掠。

在下一輪的 `feedback` 傳入 M9 的 `applied_delta`、`blocked_delta`、`grounded`、`support_id`。朝目標沒有進展時每過一個 `stall_window`，依序回報 `yield`、`retreat`、`replan`、`stuck`。退讓目的地為 `waiting_m`，缺少時停步。新路徑由上游處理。正常排隊與封鎖不累計停滯。

內建 `sample.v1` 採 0.5 秒預測，`cautious.v1` 採 0.8 秒並增加間距成本。二者共用狀態格式 1，支援相同 Windows x64 建置回放。未知候選或不相容狀態回 `CAPABILITY_UNAVAILABLE`，原狀態不變。

## 重現 M14-A03 和 M14-A05 的轉向部分

```powershell
$dir = '.runtime/m14/bridge'
& scripts/build_game.ps1 -Headless -BuildDir $dir -Modules physics,npc -Target m14_steer_test
& "$dir/m14_steer_test.exe" "$dir/crossing" > "$dir/report.json"
if ($LASTEXITCODE) { throw 'Bridge case failed' }
Get-Content "$dir/report.json" -Raw | ConvertFrom-Json | Select-Object module,finished,max_batch,closed_ticks,sweeps,tick
```

[原始場景及斷言](../../tests/test_m14_steer.cpp)固定兩側各 20 人、半徑 0.2 公尺。第 26 tick 在橋中加入倒地者，第 426 tick 移除，租期 360 tick。逐次核對 M9 的實際位移、阻擋量及橋面支撐。輸出 `report.json` 含每人等待與通行起訖，`crossing.sample.v1.jsonl`、`crossing.cautious.v1.jsonl` 含逐步位置、掃掠和封鎖紀錄。另檢查四階段停滯處理、障礙物制動、無效候選回退，並以反向輸入順序比較每次通行時間。

此案例直接呼叫 M9 的角色控制器，未涵蓋 M10 的授權、動畫根位移、外部 ORCA 實作或多工作執行緒排程。

### 獨立建置實測

Windows x64、MSVC 14.44.35207、`/O2 /fp:strict /MT`。直接連結 `steer.cpp`、`test_m14_steer.cpp` 與當時 M9 的 `character.obj`、`ccd.obj`。兩個物理來源檔在此建置後另有更新，表中只記錄此版。原始輸出保存在本機 `.runtime/m14-steer/check.json` 與 `check.*.jsonl`，可用上方命令重新產生同類結果。

| 策略 | 通過 | 最後離橋 tick | 最久等待 tick | 雙邊候位時同向連續上限 | 封鎖 tick | M9 角色步數 |
|---|---:|---:|---:|---:|---:|---:|
| sample.v1 | 40/40 | 7200 | 6915 | 2 | 400 | 7199 |
| cautious.v1 | 40/40 | 7200 | 6915 | 2 | 400 | 7199 |

兩種策略都出現持有者逾期仍在通道的情況，封鎖期間無人插入。反向輸入順序重跑後，通行紀錄一致。兩份逐步掃掠紀錄的 SHA-256 同為 `F5BDFC4CF9E40FD9AEBB5FB3CD2D1B4F43A970AEF6056792A38034CB2C5DFC14`。測試執行檔 SHA-256 為 `DE23BE9248ACB741F8F0327D113513FCA7585D14F0506B18DF5153CE11100155`。

以 `physics,npc` 合併建置、更新 M9 後再次執行，兩組結果和逐步掃掠紀錄摘要均相同。本機紀錄為 `.runtime/m14/check/bridge.json`、`crossing.*.jsonl`，`m14_steer_test.exe` 的 SHA-256 為 `8F92178898997F0AE92FC6085D71FEA4DBBDBDEA17BEAAACB06834EF9ADD17C1`。
