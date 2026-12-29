# M12–M15 驗收稽核

依 docs/game/M12.md、M13.md、M14.md、M15.md 的 A 項，對照實作、舊版實測與原始報告。未重新建置，舊證據不可直接升為 Foundry 實測。表中「案例」代表該次指定場景有證據，未宣稱通用功能完整。

## M12 世界

依據 docs/game/M12_START.md、M12_STREAM.md、M12_ENV.md。原始紀錄 .runtime/m12/world-x1vxmztn/report.json、.runtime/m12/trials/stream-1798530950010011500/report.json。

| 驗收 | 證據及狀態 | 下一步 |
|---|---|---|
| [M12-A01](M12.md) | game/world/module.cpp 以 std::jthread 對 4,096 格逆序核對 8,064 邊。scripts/m12_world.py 核對移樹與改路合併等於全建、固定屋衝突保留雙頭。 | [跨程序實測](M12_PROCESSES.md)已補單宿主及八個獨立宿主。960 條跨宿主接縫和 6,140 個永久鍵與歸屬均相同。 |
| [M12-A02](M12.md) | game/world/coordinates.cpp、stream.cpp，原點及正負十億公尺相對和道路誤差為 0；跨格球體開始接觸僅一次。 | [雙視圖分別換格](M12_REBASE.md)已驗證 M16 CPU 渲染只清除換格視圖的時域歷史。未涵蓋 GPU 歷史。 |
| [M12-A03](M12.md) | scripts/m12_stream.py 實測必要格不可讀、預取塊破壞、缺格查詢、重試及瞬移。阻塞實例停 tick 1、另一份到 2，重播一致。 | [真實讀取延遲](M12_LATE.md)已驗證逾時後改變目的地，晚到結果不會覆蓋新世代。 |
| [M12-A04](M12.md) | game/world/environment.cpp，[宿主交接](M12_ENV.md)及[完整報告](M12_ENV_RESTART.json)。24 小時最大水帳差 1.237e-10 m³，乾盆、交通及生態差 0，附三張 M11 PNG 摘要。 | 已實測舊宿主退出，新宿主讀回相同卸載狀態後重載。未驗異常終止。 |
| [M12-A05](M12.md) | [雙視圖實測](M12_VIEWS.md)在低負載下各跑一輪基準與三輪更新版，36,000 幀均提交，逐幀影像及串流摘要吻合。暖機後無必要格等待，更新版程序私有與 DXGI 本地用量峰值分別為 256,155,648 和 63,692,800 B。 | 更新版提交 p95 為 0.1964、0.1875、0.1832 ms，基準 0.5775 ms。初版並行負載下三輪超過 2 ms。G1 實機待驗收。 |

## M13 動畫

依據 docs/game/M13_RESULTS.md、M13_SKIN_RENDER.md、.runtime/m13/integrated.json，入口 scripts/m13_check.py。

| 驗收 | 證據及狀態 | 下一步 |
|---|---|---|
| [M13-A01](M13.md) | game/animation/pose.cpp。30→60 Hz 補 1 不補 6，眉形保留 0.8，雙守衛足滑最大 2.23e-16 m。 | 案例成立，擴展連續玩家角色。 |
| [M13-A02](M13.md) | game/animation/motion.cpp。IK 跳變 0 m，殘差 0.77889 m，骨長守恆，撞牆解除後前進 0.05 m。 | 案例成立。 |
| [M13-A03](M13.md) | game/animation/rag.cpp。靜止、等速、偏心衝量各 0、1、3 J，旋轉門 0.222273 秒擋住，移除才交還。 | 案例成立，分區與支撐由呼叫者給定，宜接 M12。 |
| [M13-A04](M13.md) | game/animation/module.cpp。隔離 seek，4 個通知鍵無重送，結尾一次，鏡頭、輸入歸還。M10 燈塔另驗 tick 3、4。 | 案例成立。 |
| [M13-A05](M13.md) | game/animation/skin.hlsl、scripts/m13_skin_render.py。Windows D3D12/Vulkan 12 張、12,960 頂點最大 0.000243 mm，CPU 掛點一致，缺骨拒換另驗。 | 已驗無渲染組態，Linux 原封編輯器僅 CPU；獨立無 GPU 機器及 Linux GPU 路徑另驗。 |

## M14 NPC

依據 docs/game/M14_RESULTS.md、M14_STEER.md、M14_LOD.md、M14_INTEGRATION.md。

| 驗收 | 證據及狀態 | 下一步 |
|---|---|---|
| [M14-A01](M14.md) | game/npc/session.cpp、tests/test_m14_behavior.py。關門追最後位置、缺格未知、tick 4 遺忘，恢復後攻擊有冷卻。 | 案例成立。 |
| [M14-A02](M14.md) | game/npc/nav.cpp、.runtime/m14/evidence/nav_test_stream.json。雙實例舊票據拒絕、落在安全前綴、改道 6,003 ms，另一側 2,001 ms，唯一交接。 | [M10 島上自主步行](M14_ISLAND.md)分別 4,019 和 3,945 步抵達。測試控制分格可用時刻，未量測磁碟延遲。 |
| [M14-A03](M14.md) | game/npc/steer.cpp、tests/test_m14_steer.cpp。兩策略各 40 人，阻擋 400 tick，7,199 次掃掠。 | [M12 河道上方的 M10 橋面](M14_ISLAND.md)實測 40 人通過，過期 74 步仍保留已入橋者的預約。 |
| [M14-A04](M14.md) | game/npc/lod.cpp、tests/test_m14_lod.cpp。1,000 人 100 次切換，第 50 輪回滾，30 萬狀態核對。 | [真實落點](M14_LANDING.md)補驗 M9 與 M10 車體、M12 三格住戶，301,000 筆成員交易欄位一致。 |
| [M14-A05](M14.md) | tests/test_m14_behavior.py、tests/test_m14_steer.cpp。守衛 1/4 執行緒前 10 tick 相同，無效版本拒絕，第 12 tick 換候選，兩內建策略通行。 | [獨立編譯的轉向評分器](M14_SWAP.md)已補測通行、版本鎖、缺件與回退。重播限同建置。 |
| [M14-A06](M14.md) | game/npc/city.cpp、docs/game/M14_TIDE_TIMING.json。啟用選配排程，六輪 43,200 步，單城 p99 6.26–7.20 ms，四城 15.22–16.04 ms，231 超時。 | hardware_qualification 為 not_evaluated。S1 無 GPU 實機重測。整城案例無網路渲染。 |

## M15 連線

依據 docs/game/M15_RESULTS.md、M15_LATENCY.md、scripts/check_m15.py、.runtime/m15/optim-final.json。

| 驗收 | 證據及狀態 | 下一步 |
|---|---|---|
| [M15-A01](M15.md) | game/network/transport.cpp，Windows 和 Linux 兩外部程序加入，錯版 simulation_digest 拒絕。 | [七球與八球的原包對照](M15_COLLISION_JOIN.md)確認錯版在建立角色前被拒，持久回復點不變。無圖形及音效裝置 Windows 主機待實證。 |
| [M15-A02](M15.md) | game/network/module.cpp。同 tick Alice 成功、Bob 拒絕，重送不重發，觀眾無背包及動作權。 | 案例成立。 |
| [M15-A03](M15.md) | game/network/replication.cpp、.runtime/m15/optim-final-A03.json。720 步，丟 60 包，1 次重同步，601 步一致，重複 0。 | [原生客戶端串流](M15_LIVE.md)已測正常連線、預定故障與即時推送。TCP 回環，未驗證跨主機資料報。 |
| [M15-A04](M15.md) | game/network/simulation.cpp、.runtime/m15/optim-final-A04.json。隔離測試偏差 0.4 m，跳 1 次，兩組箱體衝量 58.16 N·s，門及過期可見性符合。 | [雙實例玩家連線](M15_LIVE.md)已驗預測、接觸停用及過期視線。限平台地圖與指定目標。 |
| [M15-A05](M15.md) | game/network/module.cpp。兩個中斷點重啟後僅目的地持有玩家、鑰匙，舊任期遭拒，另一實例進 5 步。 | [M12 海岸公路移交](M15_TRANSFER.md)已比對獨立生成的格檔、雙落點、舊串流撤銷及對照島第 5、10 步。限同一持久交易索引。 |
| [M15-A06](M15.md) | docs/game/M15_TIDE_TIMING.json。16 位本機 TCP 客戶端、雙實例三輪各 7,200 正式步，p99 9.35、7.69、7.10 ms，啟用選配排程。 | qualifies_as_S1 為 false。S1 + 異機按 docs/game/M15_ENDPOINT.md 重測。 |
