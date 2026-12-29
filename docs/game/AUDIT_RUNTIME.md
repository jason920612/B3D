# M06、M07、M08、M10 原驗收條件稽核

以 docs/game/M06.md、M07.md、M08.md、M10.md 各自原驗收表為準。工作樹基線 7d48fb1，唯讀檢視既有紀錄及測試，不重編。以下列的是當時受測版本的能力，不推定 Foundry 新版也通過。表中檔名為相對專案路徑，裸檔名的說明文件位於 docs/game/。本機證據鍵如下。

- R6 = .runtime/m6/evidence/20261229-071842-2df141e479444437b8a3fa2668ef83a5/。summary.json 八項 status 全為 passed，ctest_exit 與 cli_exit 均為 0。M06_RESULTS.md 記載原生檔摘要 87923155…。
- R7 = .runtime/m7/verification/lighting-224/。report.json 有 graph7 及 A01 至 A05 各雙後端共 11 項 passed。M07_RESULTS.md 記載宿主 615ce582…。
- R8 = demo/m8/gui/run-jxpwlctg/。gui.json 和 frames-104zjjoy/check-x82ovou3/frames.json 分別保存 GUI 與原生試玩。其他證據見 M08_RESULTS.md。
- R10 = .runtime/m10/。bot/route-nli2yde2/report.json、sessions/sessions-ze2_jw1e/report.json 及 frames/gpu-9n_rbczx/full-*.json 是不同次實驗。M10.md 的「下列均待執行」未反映後續 M10_START.md 及逐項紀錄。

| 原條件 | 可查證結果及實作 | 尚缺條件 / 責任 |
|---|---|---|
| [M06-A01](M06.md) | scripts/verify_m6.py、R6/cli 兩程序兩實例讀回 60、0，僅系統 PATH，附匯入表 | 環境。開發機仍有 Python、Blender 和 GPU，另需無三者的主機。 |
| [M06-A02](M06.md) | 同腳本及 R6/cli，101 個、15 頁、兩槽、99 完成 120 步，超限與取消均未取得租約 | 本機情境通過。預留帳目不代表整個程序工作集。 |
| [M06-A03](M06.md) | 同腳本及 R6/cli，單一勝者，重送不前進，61 步故障保留 60 步狀態、亂數及事件游標 | 本機通過。 |
| [M06-A04](M06.md) | 同腳本及 R6/cli，單工與四工重播得 127，副本 120，差異步 73，無外部派送 | 本機通過。 |
| [M06-A05](M06.md) | game/tests/ecs_test.cpp、graph_test.cpp 與 R6/M06-A05-*，實體換群、舊代碼、循環、雙寫拒絕 | [原生觀測](M06_PROOF.md)已逐項保存查詢、衝突邊、系統順序及拒絕前後摘要。 |
| [M06-A06](M06.md) | game/tests/codec_test.cpp、store_test.cpp，R6/M06-A06-*，未知欄位、損壞、不相容、發布中斷 | [快照副本證據](M06_PROOF.md)已記錄損壞位置及中斷後三次獨立程序讀回原檔。未模擬實際斷電。 |
| [M06-A07](M06.md) | game/tests/modules_test.cpp、modules_restart_test.cpp，R6/M06-A07-*，含影子比較、ABI、授權、舊租約與重啟 | M6 範圍通過。MODULES.md 後續 GPU 在途租約與玩家包缺件須另外取證。 |
| [M06-A08](M06.md) | game/tests/process_test.cpp，R6/M06-A08-process_test.log，甲 60 後失聯，拒舊租約再至 61，乙至 120 | 本機通過。 |
| [M07-A01](M07.md) | scripts/verify_m7_window.py、R7/A01，RTX 4060 兩後端 256² RGB/ID 相同，雙窗各 20 輪帳歸零 | 本機功能通過。 |
| [M07-A02](M07.md) | scripts/verify_m7.py 的 rays、R7/A02，4.9497474683、5、4 m，深度皆 4 m，法線誤差 0° | [Foundry 射線比對](M07_RAYS.md)已用 M9 核對 418 個像素，距離最大差 1.78 × 10⁻¹⁵ m。 |
| [M07-A03](M07.md) | scripts/verify_m7_batch.py、R7/A03，非互動視窗站，64×2×2，雙幀預算實測峰值一幀，過期、超額、取消與重送已測 | 本機排程通過。不存在的 adapter_id 只驗證裝置不可用，無 GPU 實機仍缺。 |
| [M07-A04](M07.md) | scripts/verify_m7_shader.py、R7/graph.json、R7/A04，驗證圖零提交、拒錯位及編譯失敗、相容換版並還原 | 本機通過。 |
| [M07-A05](M07.md) | scripts/verify_m7_loss.py、R7/A05，提交、等待、讀回三階段注入，復原一次，重建失敗不發布 | 受控注入通過，未觀測驅動真失效。 |
| [M07-A06](M07.md) | scripts/bench_m7.py、M07_BENCH.md、.runtime/m7/verification/a06-rdwlwl2d/report.json。六輪僅 D3D12 第三輪 p95 8.82、p99 12.21 ms 同時達標 | 未達。開發機曾與建置並行，需區分 CPU 等候與 GPU 工作量，正式須 VALIDATION.md 指定 G1 5600/32 GiB/3060 12 GiB 兩後端每輪達標。 |
| [M08-A01](M08.md) | scripts/check_m8_gui.py、check_m8_gui_frames.py、R8，真實 Blender 4.5.18 調燈及雙城 CLI，重開藍牆與 ID 保留，tick 3 只一局改色，每圖 2,287 個相關像素 | 本機通過。取樣為固定相機離屏圖，未驗面板 Play/Stop。 |
| [M08-A02](M08.md) | tests/test_m8_sync.py、.runtime/m8/sync-898461c7/、M08_SYNC.md，10 項含衝突、過期、重送、單物件位置帶回、原件未改 | 本機通過，限白名單。 |
| [M08-A03](M08.md) | tests/test_m8_exchange.py、.runtime/m8/asset-tests-89c138931c8242a0b8991aba493c0ed1/exchange.log 七項 OK，四種交換及缺件，M08_EXCHANGE.md | 本機資料往返通過，USD 使用 usd-core 25.11。 |
| [M08-A04](M08.md) | tests/test_m8_assets.py、.runtime/m8/asset-tests-e3e919c192e6463d97a7ff45985553dd/assets.log 五項 OK，scripts/check_m8_portable.py、.runtime/m8/evidence/73794ade2d2d4912a8c9beadd2de8aea/result.json 核對 2/3/6 步 | 確定性、重用、損壞拒絕及執行器隔離目錄已測。需另有無 Blender 環境。 |
| [M08-A05](M08.md) | tests/test_m8_blend.py、M08_BLEND.md。兩個真實 Blender 建置並行，未授權拒絕，授權烘焙及原生均為 60 m²，可再編輯 | 紀錄支持特定道路案例，原報告在臨時路徑，非任意節點保證。 |
| [M10-A01](M10.md) | M10_CONTROLS.md、M10_AUDIO.md、M10_START.md，測過模擬鍵盤、離線混音、隱藏視窗 GPU 回放 | 環境及人工。乾淨 Windows 離線實體鍵鼠與重綁手把全程、UI/聲像及錄影待做。[AUD-02/03](M10_AUDIO.md)已驗證無聲與記憶體混音的 5,207 步玩法摘要、路由與循環切換的雙世界隔離。實體播放、拔插及實聲摘要仍待驗。 |
| [M10-A02](M10.md) | scripts/verify_m10_bot.py、R10/bot 回放成功。R10/frames/gpu-9n_rbczx/ 的 full-headless、full-d3d12、full-vulkan、full-restore 四份原始 JSON 同為 5,207 步，摘要 50d575e9…，兩 GPU replayed 為真。R10/sessions 獎勵 1 | 本機路線通過。該 GPU 目錄 report.json 的 tick 10 為短軌，請讀 full-*。無 GPU 後端與無實體 GPU 主機分開記錄。 |
| [M10-A03](M10.md) | tests/test_m10_quest.cpp、game/play/quest.cpp、scripts/check_m10_sessions.py，遮擋、封出口、第 119 步取消、重讀重送、單次獎勵。測試預先寫 driver=p2 | [雙玩家實測](M10_SEAT.md)已補上正逆序送達、同一步爭座、重試、離線與轉出。本機 Windows 回送，未驗跨主機。 |
| [M10-A04](M10.md) | tests/test_m10_graph.cpp、M10_GRAPH.md，布局與語義、150 步、循環、舊版、超額及拒絕外部腳本 | [Tk 與 CLI 往返](M10_GRAPH_ROUNDTRIP.md)以合成畫布事件補驗拖線及持續步修改，錯誤 ABI 等七種候選被拒，新舊版皆可獨立通關及回放。 |
| [M10-A05](M10.md) | R8 有兩局換色，M10_CONTROLS.md 有交接，M18_WRITEBACK.md 有升降門，分屬不同實驗 | [三局實測](M10_SIGN.md)已補同次 Blender 改色、單局換版與回退、控制交接、取消及其他局續跑。測試使用開發機整合版。 |

## 開發順序

1. M10-A05 已串接 Blender、資產、試玩與多實例 CLI。此項直接驗證 AI 是否能在不干擾其他世界時改一局。
2. M10-A03 已對同一輛車用 M15 同步兩份輸入。M10-A04 已補獨立 GUI 操作和舊圖重播。
3. M07-A02 已用相同場景幾何與相機起點完成 M9 求交比對。M06-A05/06 已補機器可讀細項。
4. M07-A06 在開發機安靜時段診斷，再移到指定 G1。M06-A01、M07-A03、M08-A04 與 M10-A01 另排乾淨環境和實體裝置。
5. [M10 預載地圖](M10_ISLAND.md#來源和限制)已實際執行道路工具、城市算子，轉換 M5 燈塔網格，並用 M12 三格、兩個世界和獨立玩家驗證。範圍為指定來源及任務路線，未包含整座展示島、任意城市配置或本版硬體 GPU 驗收。
