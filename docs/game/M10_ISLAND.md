# 海島關卡與任務交易

M20 建置快照會一併保存六份 M5 原件、[地圖編譯器](../../scripts/build_m10_island.py)及內嵌資料，從隔離副本重新產生內容並逐位元核對。若原件缺失或內嵌資料過期，會在原生編譯前停止。這個步驟只適用於導入內嵌地圖後的建置，Seawall 仍使用舊地圖。

[地圖配方](../../game/play/island.cpp)與[任務規則](../../game/play/quest.cpp)由每個試玩實例分別驅動。內建版本將遊戲用幾何編入程式，在離線執行時重建，無須開啟 Blender。需要變更碰撞尺寸時修改 `terrain`，渲染、聲學及角色的查詢都從同一份牆體建立。

## 路線

單位為公尺。角色位置記在足底，初始朝 +X，+Z 朝上，+Y 在左方。公路中央為 y=32。使用 WASD、滑鼠和 E。座位中的空白鍵是煞車。完工後可用 S 沿原路倒車回港。

| 地點 | x | 操作及可觀察結果 |
|---|---:|---|
| 港口與守塔人 | −14、−12.5 | 面向守塔人交談，拒絕後仍能重談。接下工作出現 `accepted`。 |
| 路障、倉庫、保險絲 | −10、−7、−5.6 | 0.30 m 路障超過步高 0.25 m，跳過後開門。進屋靠近保險絲，拿取後進入 `equipped`。 |
| 車位與藍牆 | 0、300 | 對車按 E 上車，穿越 x=256、512 的分區線，經 `city/west/homes/lot-01`。由四輪接地計算驅動和制動。 |
| 塔前與階梯 | 600、603–604.9 | 車速減至每秒 0.5 m 以下再下車。若車側無可站立空間仍留在座位。三級階梯各升高 0.20 m。 |
| 塔門與配電盤 | 605、608 | 開門後面向配電盤使用 `repair`。中斷會釋放保留，持續 120 步後扣除一枚並通電。 |
| 回程 | 0 | 返回港口停車並下車，`returned` 變為 true。完成後可繼續遊玩。 |

角色與車輛分別呼叫 M9 的 `character` 和 `vehicle`。角色用直立膠囊，半徑 0.30 m、高 1.80 m。下車按左、右順序檢查離座掃掠、膠囊重疊及腳底支撐。準星從眼高 1.55 m 向前投射最長 2 m 的射線，保險絲需靠近至 1.05 m 內。門片擋住的物品無法拿取。視圖中的 `marker` 是任務路標，實際可操作的對象由 `target` 提供。

## 可重跑檢查

建置啟用 assets、physics、play 的版本，使用同一建置資料夾執行下列測試。

```powershell
./scripts/build_game.ps1 -BuildDir .runtime/m10/check -Modules assets,physics,play -Target test_m10_quest
ctest --test-dir .runtime/m10/check -R '^test_m10_quest$' --output-on-failure
```

[驗收程式](../../tests/test_m10_quest.cpp)以自主玩家行走正常路線，在副本檢查駕駛座被佔用、出口封鎖、高速下車、修復第 119 步取消、半途序列化及完成後重送。測試檢查七個地標依序抵達、獎勵僅一筆及新實例未通電。插入 `sealed_door=true` 可另行測試倉庫門被封鎖時的失敗路線。

## M18 編輯互動門

在 M8 資產中保留 `tower_door` 或 `warehouse_door` 節點 ID，並指定非空網格。試玩啟動時會將父節點和門板的局部矩陣依序相乘，以轉換後的頂點建立世界座標碰撞盒。任務標記、準星兩公尺互動檢查、角色碰撞與聲音遮擋共用這份位置。旋轉後採世界軸對齊的包圍盒，斜放門板的碰撞範圍可能大於畫面。平面沿零厚度方向保留 1 cm 碰撞厚度。

用[範例門](../../game/editor/tower_door.gltf)編輯位置後，重新編譯並用新 `manifest_digest` 開始另一份試玩。改動碰撞的版本不接受 `game.play.update` 熱換，原局保持舊位置。開門後移除碰撞與互動目標，並隱藏匯入門板。只有門板位置隨編輯而變，門框、階梯和配電盤維持原位。

Windows x64 獨立建置 `.runtime/m10/door` 通過 `test_m10_door`、`test_m10_quest` 和 `test_m10_session`。[門測試](../../tests/test_m10_door.cpp)檢查父節點位移、舊位置互動被拒絕與開門後遮擋消失。[M18 編輯器整合測試](../../scripts/check_m18_door.py)將中心 (605,32,1.8) m 移至 (606,32,1.8) m。關閉編輯器後，兩局分別在第 2530 與 2543 步開門，第 5207 與 5205 步返港。報告位於 `.runtime/m18/door-final/report.json`，這次建置未替換原發行包。

## 來源和限制

開發版的預設玩家、編輯器與伺服器共用[內嵌地圖](../../game/play/island_cooked.hpp)。[編譯工具](../../scripts/build_m10_island.py)讀取[角色綁定](../../examples/start/island.json)與五份既有 M5 來源。只在烘焙時使用 Python。原生程式載入時會核對整份地圖的 SHA-256。用 `b3d-island --capabilities` 查看 `island.content_sha256` 及 `island.bindings`。這項變更尚未收錄於 Seawall 或更早的離線包。

| 來源 | 實際轉換 | 驗證邊界 |
|---|---|---|
| [M5 燈塔](../../examples/start/lighthouse.json) | 轉換七個塔體網格，共 2,030 個頂點與 3,716 個三角形。保留 `Beacon_Lamp` 的發光切換，中心為 (607.5, 32, 16.03) m，生成鍵為 `lighthouse/Beacon_Lamp` | M12 的 (600, 50, 9) 是整塔區域代理，與可玩燈泡同一格。另建可進入的底座、階梯和門。展示島的樹林、海岸、門板、石階及 Blender 節點材質未移植 |
| [道路工作流](../../examples/tools/road/workflow.json)及[工具](../../examples/tools/road/manifest.json) | 執行兩個 `city.road-surface` 步驟，沿 X 重複 30 對。每個節點沿用 `road/span-0` 至 `road/span-59`，寬 6 m，長度合計 600 m | M12 在 256 和 512 m 處切成 62 片。M10 合併成單一碰撞殼 `road` 避免車輪觸及內縫。兩者上表面高度均為零，厚度各為 0.2 與 1 m |
| [城市](../../examples/city/world.json)及[版本鎖](../../examples/city/lock.json) | 實際執行 `b3d.city.evaluate`，採用種子 42、1,000 人、西區十個建築生成鍵及第一棟的藍牆覆寫。按 M12 放置在 x=300…498、y=46 m | 逐棟核對 M12 地形高度、實際網格與碰撞盒。這份固定任務配置不接受其他人口數或未解決的覆寫衝突。居民數屬城市來源資料，沒有生成 1,000 名行人 |

`game.play.entities` 可一次查詢多個實例。每個實例回傳內嵌地圖的 `island`，包含六份來源的摘要、烘焙版本、24 fps 來源和 60 Hz 模擬時間基準。節點的 `source.generation_key` 是穩定生成鍵，`matrix` 是局部變換。路段的局部頂點另有起點偏移，不能單用節點平移量推算整段範圍。`collision` 回傳街屋或共用路面實際碰撞盒。自訂 `--content` 仍是顯示覆寫，除互動門之外不會改動碰撞殼。

### 重建與驗收

在完整專案中，CMake 會核對六份來源的摘要，讀取文字時將 CRLF 正規化成 LF。匯出的原生來源套件省略烘焙腳本及範例，只需要已核對的內嵌地圖。修改來源後，使用 `--header` 寫入新路徑，確認差異才替換生成檔。工具拒絕覆蓋既有檔案。烘焙會檢查任務、角色、門、車位、保險絲等十二個綁定，原生測試再用初始場景確認所有目標確實存在。

```powershell
python -B scripts/build_m10_island.py --check
python -B scripts/build_m10_island.py --header (Join-Path $env:TEMP "$([guid]::NewGuid()).hpp")
./scripts/build_game.ps1 -Headless -Modules assets,physics,play,world -Target b3d-game,b3d-island,test_m10_island_sources,test_m10_door,test_m10_quest -Jobs 2
$bin = ".runtime/game/build"
& "$bin/test_m10_island_sources.exe"
& "$bin/test_m10_door.exe"
& "$bin/test_m10_quest.exe"
python -B scripts/check_m10_island_sources.py --host "$bin/b3d-game.exe" --player "$bin/b3d-island.exe"
python -B scripts/verify_m10_bot.py --binary "$bin/b3d-island.exe"
```

[Windows 本機紀錄](M10_ISLAND_SOURCES.json)涵蓋[來源及 CLI 測試](../../scripts/check_m10_island_sources.py)、[M12 原生幾何比對](../../tests/test_m10_island_sources.cpp)及[自主玩家](../../scripts/verify_m10_bot.py)。兩個世界分別查回 77 個節點，軟體快照成功，18 種錯誤輸入均被拒絕。自主玩家在第 2,817 步修復燈塔，第 5,207 步返港。獎勵只領取一次，重播及離線讀檔的遊戲摘要一致。Windows 和 WSL2 均能重建相同地圖。這輪僅驗證 Windows 四模組原生建置與軟體畫面，實體裝置、人類通關、進階渲染與新版發行包仍需另驗。
