# M17　碎片自由飛行與碰撞

同時建置 `effects` 及 `physics` 後，可在 [fracture](M17_FRACTURE.md) 系統加上 `debris` 物件。固定步為 1/60 秒，每個系統各有自己的 M9 世界及接觸歷史。省略時維持原本只交接分割瞬間的行為。未建置物理模組時要求自由飛行會收到 `CAPABILITY_UNAVAILABLE`。

## 從 CLI 預切木板

使用含上述模組的宿主與[新工作空間](M17_START.md)。以下範例以 10 J 打斷木板連結，同步在左板質心右方 0.25 m 給予沿 Y 的 1 N·s 外衝量。若只想斷開，省略 `debris_impulses`。各筆作用點使用世界座標，預設為該片當步質心。

```powershell
$r = .\b3d.cmd game runtime create coast --fixture counter --workspace $ws --json | ConvertFrom-Json
$id = $r.result.items[0].instance_id
.\b3d.cmd game effects configure $id --tick 0 --systems '[{"system_id":"gate","type":"fracture","debris":{"restitution":0.5}}]' --workspace $ws --json
.\b3d.cmd game effects trigger $id --entity-id gate --system-id gate --source player --tick 1 --sequence 1 --kind load --payload '{"point":[0,0,0],"work_j":10,"debris_impulses":[{"fragment_id":"left","impulse_ns":[0,1,0],"point_m":[-0.75,0,0]}]}' --workspace $ws --json
.\b3d.cmd game effects step $id --steps 2 --workspace $ws --json
.\b3d.cmd game effects inspect $id --system-id gate --fields '["split","bodies","sweeps","balance","debris_world","debris_ledger"]' --workspace $ws --json
.\b3d.cmd game effects restore $id --tick 0 --workspace $ws --json
.\b3d.cmd game effects step $id --steps 2 --workspace $ws --json
```

## 碰撞與能量

- `debris.gravity_mps2` 預設為三維零向量，`friction` 及 `restitution` 預設為 0。`walls` 可放最多 256 個靜態盒，逐一提供 `id`、中心 `position`、半尺寸 `half` 和可選的摩擦與恢復率覆寫。牆是本系統的局部碰撞邊界。分割時所有子體都必須是單片。動態複合體、轉動箱的俯仰或翻滾外衝量尚未支援。
- `split.before` 及 `split.after` 只記分割瞬間。耗在連結的功見 `work_ledger`。每次 `load` 另可傳 256 筆以下的碎片外衝量，必須在這筆觸發後完全解連且不再固定。若須先處理另一筆載荷，請先提交前一步，因為每筆 trigger 都會獨立預演。衝量作用在分割之後，外功按質點作用位置衝量前後平均速度計算。分割當步即執行第一次 M9 積分。
- 已分離的碎片再次碰撞時按 M9 材料及低速門檻處理。初次貼合的裂面、以及事先在系統 `contacts` 陣列登記的 `fragment_id` 與 `wall_id`，會先以 M9 幾何確認，再用零初始衝量延續原接觸。若牆支撐懸空、重複登記或穿透，配置失敗。只有明示延續的牆接觸會抑制初撞反彈。固定片與靜牆在解除固定前保留此紀錄。
- 系統 `supports` 以固定件 ID 對應 `{"fragment_id":"left"}`，只支援無預載、起始靜止的固定件。最後一個固定件收到 `release` 才恢復該片動態，無額外起飛能量。`debris_ledger.support_reactions` 是固定件施予碎片的合衝量與對世界原點的角衝量，包含抵消重量及接觸所需的部分。`wall_reactions` 是牆收到的接觸衝量與角衝量。固定點與牆均無位移。
- `debris_world.energy` 是 M9 當步動態物體帳，記錄分島、接觸耗散、外功、動量與能量殘差。`balance` 按全部碎片重建，`debris_ledger.total_j` 也包括固定片的重力位能。兩者不可重複相加。半隱式重力積分會保留數值耗散。若 M9 當步未解釋增能超過 `1e-7 × (1 + 初始動能 + |外功|)`，整步拒絕。
- `shells` 公布球或繞 Z 軸轉動的盒與更新後的世界包圍盒。`sweeps` 使用凍結姿勢的真實形狀進行 M9 探針查詢，對象只含碎片。碰撞歷史、載荷與支撐會隨快照還原。外部場景及其他系統不自動共享這個局部物理世界。

## 重驗

```powershell
.\scripts\build_game.ps1 -Headless -Modules effects,physics -BuildDir .runtime/m17/debris-build -Target b3d-game -Jobs 2
python -B scripts/m17_debris.py --exe .runtime/m17/debris-build/b3d-game.exe --output .runtime/m17/debris-repeat
```

輸出請使用新目錄。[驗收腳本](../../scripts/m17_debris.py)保留請求、逐步快照與報告。兩種後端使用同一數值核心，另以解析動量、慣量、撞擊時間及探針比例比對。

## 本機結果

Windows x64 10.0.26200 的 Release 無視窗宿主 SHA-256 為 `9fcf41de64f928606ef12840bc26e573d15d72f8e72df7a3da5309119b802801`。原始資料在 `.runtime/m17/debris-trial1/`，`report.json` 摘要為 `706c5fad37111e3a541bf9751a5f92e5dd3177737d0ae01b8980fc9c237b5cf4`。CPU 與 audit 每端均完成七組檢查。舊版 [A01、A02](../../scripts/m17_fracture.py) 的輸入另在這兩個後端通過。上方範例的六個 effects 命令由 Python CLI 呼叫同一宿主，回到第 0 步重播後與原先第 2 步摘要相同。

| 情境 | 觀察值 |
|---|---|
| 兩顆球純分割及飛行 | 動能 4.4 J、角動量 Z 分量 4.4 kg·m²/s、總線動量 0，偏離球心的探針符合解析球面交點 |
| 裂面壓緊、分離再碰 | 初次相向各 1 N·s 後靜止，碰撞耗散 1 J。分離後回撞於該步 1/120 秒發生，法向衝量 4 N·s，兩球各以 2 m/s 反向離開 |
| 貼牆與初撞 | 對同一面完全彈性牆，登記的舊支撐收到 −1 N·s，初次碰撞收到 −2 N·s，兩者都不做功 |
| 固定與釋放 | 重力 −6 m/s²，支座給 1 kg 碎片的向上衝量 0.1 N·s，解除後速度為 −0.1 m/s |
| 固定片貼牆再釋放 | 牆接觸延續，恢復速度目標 0 m/s，衝量 0.5 N·s |
| 受損木板 | 9 J 加 1 J 並重送，仍只斷一次，旋轉後探針符合解析面交點 |
| 六個拒絕案例 | 未證實支撐、初穿牆、箱體翻滾、翻滾外衝量、仍有複合子體、未解連時受外衝量，皆未切換已提交版本 |
