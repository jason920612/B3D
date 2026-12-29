# M09、M11、M16、M17 原生實作及驗收差距

這是對現有不同版本的文件、實作、測試及原始摘要的靜態稽核，未將舊版測量推定為 Foundry 結果。下文文件及 JSON 以 docs/game/ 為根，C++ 路徑依序以 game/physics/、game/lighting/、game/advanced/、game/effects/ 為根。數字只代表該測例。開發可在本機推進，硬體需指定環境，證據需補錄或重驗。

| 項目 | 已有實作及證據 | 待補與優先方向 |
|---|---|---|
| [M09-A01](M09.md) | solver.cpp 與 tests/test_m9_solver.py，M09_RESULTS.md 彈撞 (0,2)、非彈撞 (1,1) 並損 1 J，兩廣相殘差達標 | [三球碰撞及三軸角動量](M09_ENERGY.md)已補驗。異常增能拒絕限於瞬時求解與位置投影，重力及車輪仍只記帳 |
| [M09-A02](M09.md) | ccd.cpp 與 tests/test_m9_ccd.py，120 m/s 球首觸 0.00791667 s，區間寬約 2.84e−14 s，擦空無誤撞 | 數值符合。證據補可攜見證點原始紀錄 |
| [M09-A03](M09.md) | ccd.cpp angular_path，整圈首觸角 1.53078565 rad，預算不足保留 tick 0、無事件 | [箱型掃掠](M09_ROTATION.md)可指定任意固定轉軸。[三軸積分與雙門共同碰撞](M09_ROTATION_DYNAMIC_TEST.md)已有實測。每對箱體仍採一個代表點，控制器接觸及關節僅支援原偏航模型 |
| [M09-A04](M09.md) | character.cpp 與 tests/test_m9_character.py，階高、坡限、低頂、2 m/s 離臺、重送單跳 | 測例符合。限制為直立膠囊及每步單一推物 |
| [M09-A05](M09.md) | vehicle.cpp 與 tests/test_m9_vehicle.py，乾濕地 14.21010、28.54446 m，偏差均低於 1%，離地無牽引 | 證據為逐輪 JSON 和側視 SVG，補底盤動態錄影。開發俯仰、側傾 |
| [M09-A06](M09.md) | solver.cpp、query.cpp 與 tests/test_m9_query.py，3600 步、末 600 步 5 mm，喚醒、觸發、鉸鏈與缺區 | 指定測例有紀錄。補公開接觸追蹤、跨區載入後重查 |
| [M09-A07](M09.md) | tests/test_m9_route.py 與 .runtime/m9/capture-1798530766977452700/report.json，634 步雙路重播、候選對 6–12、峰值 8,396,800 B | 開發兩廣相共用近相與求解器，尚缺真正替代解算。證據為 30/60 Hz 取樣 SVG 與牆鐘，補 CPU 步時、實際遊玩影片及顯示更新率 |
| [M11-A01](M11.md) | optics.cpp、.runtime/m11/optics/results.json，光度和多種灰卡最大相對差 1.39e−7，黑光及單位拒絕見 M11_OPTICS.md | [D3D12 光度校正](M11_OPTICS_GPU.md)最大相對誤差 2.10 × 10⁻⁷ |
| [M11-A02](M11.md) | 同檔白爐含界面校正，最大反射 0.988304、最大積分差 0.0000241 | [GPU 白爐與正式畫面](M11_OPTICS_GPU.md)已核對，白爐最大絕對誤差 0.0000241 |
| [M11-A03](M11.md) | shadow.cpp、.runtime/m11/shadow/verify.json 及 M11_SHADOW.md，718848 樣本、0 誤判、接觸差 0.375 texel，移動或改日照使候選失效 | [D3D12 級聯與動態遮擋](M11_SHADOW_GPU.md)已確認移牆使舊烘焙失效。深度圖仍由 CPU 建立 |
| [M11-A04](M11.md) | M11_START.md、scripts/check_m11.py，+1 EV 增益 2、3τ 消除 95.0213%，含取消與視圖隔離 | 固定 tick 有證，補 M10 活動事件與連續自動曝光重播 |
| [M11-A05](M11.md) | cluster.hlsl 與 scripts/check_m11_cluster.py 只涵蓋小圖分群直接光，9×9 校正含 34 燈，圖集拒絕見 M11_SHADOW.md | **開發** 跨實例 GPU 配額、完整正向與陰影。**硬體** G1 原生 1080p 三輪各暖機 30 s、量測 120 s，逐輪 p95/p99 ≤16.67/33.33 ms |
| [M16-A01](M16.md) | pages.cpp、scripts/m16_pages.py 及 .runtime/m16/pages/evidence.json，CPU 工作集 2.19/6.64 倍，裂洞、重疊、錯代、近景差均 0 | CPU 指定測例有證。開發 GPU 分頁與跨區串流 |
| [M16-A02](M16.md) | trace.cpp、dxr.cpp、M16_DXR.md，70 案中 62 次實際 GPU 遍歷、8 次空場景，96 個硬體候選區間皆含解析值 | DXR 測例有證。射線查詢不等同完整硬體 GI 或其他裝置，參閱 M16_SKIN_DXR.md |
| [M16-A03](M16.md) | trace.cpp 與 scripts/m16_trace.py 核對雙向權重、臨界角及平板 R=1/13、T=12/13 | 指定解析值通過，補實景玻璃多層介質的 GPU 驗證 |
| [M16-A04](M16.md) | temporal.cpp、scripts/m16_temporal.py 及 M16_TEMPORAL.md，雙室 360 幀固定含歷史 14.56%，鏡面命中畫外實體 | [隔離修正](M16_PROBES.md)後三組誤差為 9.83%、10.64%、9.48%，皆低於 15%。尚需 G2 即時實測及其他場景驗收 |
| [M16-A05](M16.md) | 同程式兩路並行 32×24 與 16×12，露出區兩幀殘差 p95 為零，跳切與世代更換清空歷史 | CPU 小圖有證，補全解析度動態路線 |
| [M16-A06](M16.md) | M16_START.md、scripts/m16_reference.py，600 幀恢復、嚴格拒絕、兩個靜止世界 M11 降級權威一致 | **開發** 完整動態路線權威比對及分頁、GI、反射、時域整合。**硬體** G2 原生 1080p 三輪各 30+120 s，逐輪 p95/p99 ≤33.33/50 ms |
| [M17-A01](M17.md) | fracture.cpp、M17_DEBRIS.md、M17_PACKAGE.json，純分割角動量與動能均 4.4，線動量零，無預載固定件靜止 | 預切形體有證，補任意網格慣量與接觸 |
| [M17-A02](M17.md) | 同檔與 M17_RESULTS.md，9+1 J 單斷，重送、還原及破口、原碎片掃掠。單片可由 M9 接手再碰撞 | 開發動態破面重建、跨分區幾何失效 |
| [M17-A03](M17.md) | deform.cpp、M17_DEFORM.md，線段首觸 0.49，8/16 子步峰速 2.50993/2.56378，過窄拒絕 | 限線性平移與平行板，8 子步殘差 −0.384 J。開發布料自碰撞與耗散模型 |
| [M17-A04](M17.md) | fender.cpp、M17_FENDER.json，四面體緩壓至 0.8 m，10 秒回復約 1 m，體積偏差 0.207%，無翻轉 | 只驗生成拓撲，偏載網格收斂未證 |
| [M17-A05](M17.md) | 保留原直槽。另在[三維有限槽](M17_VOLUME3D_TEST.md)核算兩組 600 步，質量相對漂移 6.66e−16，四層密度、逐格通量、活塞 0.002 m³ 回退、供水及移動壁接觸均通過。 | 固壁驗證涵蓋格面通量和有限半徑球體，無獨立高速液體粒子。 |
| [M17-A06](M17.md) | 保留[固定 U 管](M17_COUPLING.md)。[三維格](M17_VOLUME3D.json)同一步破裂與偏心載重，球體交換衝量及角衝量殘差 1.09e−14、1.66e−14。獨立兩槽破裂 11.67 s 水深差小於 1 mm。 | 目前為六自由度單球，浸入式近似未排除球體積。任意形狀剛體、動態排水與即時成本仍待驗。 |
| [M17-A07](M17.md) | module.cpp、M17_PLAYER.md、M17_BREAKWATER.json，兩平台 5602 步、斷裂後重開、雙視角裁 12 粒、獨立槽位不足與影片。舊 run1/report.json 含取消和逐域成本 | **開發** cpu、audit 仍同一求解器，補獨立候選重跑 A01–A06；同版完整路線注入取消與回退。**硬體** Linux Vulkan 僅軟體開場 |
| [M17-A08](M17.md) | visual.cpp、M17_RESULTS.md、M17_PLAYER.md，32 束 90° 根部/切換誤差 0，伸長 1.78e−15，停用裝飾權威一致 | 診斷測例與實拍分屬不同輪次，補同版雨中旗、導引尖端與風場曲線對時 |
