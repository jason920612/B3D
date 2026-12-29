# M17 原生模擬與碼頭支線

此頁記錄原始碼實作。詳見[原生驗收紀錄](M17_RESULTS.md)及 [M17 完整需求](M17.md)。數值使用 SI，座標 Z 向上，每步 1/60 秒。獨立求解器不需要 Blender 或 GPU。

## 建置、建立實例與重播

在 Windows x64 專案根目錄執行。自訂建置目錄僅供驗收腳本使用。一般 CLI 使用共用目錄下已含 effects 的整合建置。先建立新工作空間，再從 runtime.create 取得 instance_id。

~~~powershell
.\scripts\build_game.ps1 -Modules effects -Headless -BuildDir .runtime/m17/check
python scripts/m17_accept.py --exe .runtime/m17/check/b3d-game.exe
python scripts/m17_cli.py --exe .runtime/m17/check/b3d-game.exe
~~~

~~~powershell
$ws = ".\dock-lab"
.\b3d.cmd workspace init Dock --path $ws --json
$r = .\b3d.cmd game runtime create coast --fixture counter --workspace $ws --json | ConvertFrom-Json
$id = $r.result.items[0].instance_id
.\b3d.cmd game effects configure $id --profile dock --tick 0 --workspace $ws --json
.\b3d.cmd game effects trigger $id --entity-id gate --system-id gate --source player --tick 1 --sequence 1 --kind load --payload '{"point":[0,0,0],"work_j":10}' --workspace $ws --json
.\b3d.cmd game effects step $id --steps 1 --workspace $ws --json
.\b3d.cmd game effects inspect $id --system-id gate --fields '["sweeps","shells"]' --workspace $ws --json
.\b3d.cmd game effects restore $id --tick 0 --workspace $ws --json
.\b3d.cmd game effects step $id --steps 1 --workspace $ws --json
~~~

每個實例在同一工作空間和分支下有自己的 effects 歷史。M6 計數器與獨立求解器各有步數，game.runtime.step 不會順帶推進效果。多目標分別鎖定、提交，部分失敗回 PARTIAL 與每個 instance_id 的結果。重新 configure 需使用最近一次 effects 回覆的 revision 作為 --base-revision。舊狀態可經 inspect --revision 查閱。restore 回到指定步，重建未來排程，再次 step 才會重算。來源變更請在新實例重送保留的輸入。重播同一 source、sequence 只受理一次，內容不同回 IDEMPOTENCY_CONFLICT。輸入作用對象必須與 system_id 對應的 entity_id 一致。

## 系統設定

profile 可用 dock 或 custom。custom 需帶 systems 陣列，各項含獨立 system_id、type，可指定 entity_id、group、backend、precision、authority、coupling。後端 cpu 使用固定順序，audit 在獨立副本再算一次並比對完整狀態、事件和剩餘粒子額度。兩者共用數值核心。precision 限 f64，coupling 預設 one_way，liquid 可用固定 U 管導引浮體或 volume3d 浸入球體接受 two_way。group 可供查詢及錯誤定位，求解交易涵蓋該實例的全部群組。

| type | authority | 操作與能力 |
|---|---|---|
| fracture | authoritative | [預切破壞與幾何交接](M17_FRACTURE.md)，同時建置 physics 可選 [M9 碎片運動與再碰撞](M17_DEBRIS.md) |
| ccd、cloth、soft | authoritative | [有限厚度平移邊、帆布及等體積護舷](M17_DEFORM.md)，soft 可選[四面體多節點護舷](M17_FENDER.md) |
| liquid | authoritative | [有限單槽、雙槽、浮標與隔板](M17_LIQUID.md)，另有[雙向耦合導引浮體](M17_COUPLING.md)及[三維有限槽與動態固壁](M17_VOLUME3D.md) |
| particles、hair | cosmetic | [有界粒子與髮束](M17_VISUAL.md) |

wind 是同一時間取樣的三分量速度。每步按裂解、形變、液槽、髮束、粒子順序執行，各階段依 system_id 排序。liquid 的 partition_system_id 可指向同實例 fracture，讓隔板裂解在當步水位計算前連通兩槽。粒子從同一筆已解算事件讀取位置，無法增加權威事件。inspect 的 fields 只篩選系統內欄位，支援 entity_id、group、offset、limit。inputs 回傳已受理的完整輸入。trace 會回傳每一步，長軌跡宜分批提交。

budget.authoritative 是權威系統數上限，預設 64。budget.particles 預設 512，上限 65,536，按系統順序分配。budget.snapshot_bytes 預設 16 MiB，單批歷史上限 48 MiB。這些額度限制的是系統數、粒子與序列化資料，無法代替整個程序的實體記憶體限制。配額或數值不符會保留上次已發布的快照。延後的動態邊界衝突由 step 回報首個失敗步，尚未發布該批任何中間狀態。可用 --async 排程 step。

## 遊玩與量測

含 play 和 effects 的建置以 dock_enabled 啟用碼頭支線。靠近 (−8,29) 啟動木柵載荷，繞開左右木板後依次經 (−6,32)、(−4,32)、(−2,32)，各觸發半徑 1.3 m。固定載荷為 10 J。開閘後浮標上升，stage 5 是支線完成訊號，主線仍使用原有點燈條件。M10 場景使用木板碰撞殼和求解後的帆布、護舷、水面、浮標與粉塵；帆布與護舷的觸發採距離條件。具 head 或 Head 骨骼的玩家可驅動導引曲線。

純 CPU 回放可在新配置的 dock 使用 step 的 positions_m，按每步一個 [x,y,z] 提供已算好的玩家位置。不得在同一步混用手動 trigger。位置代表回放輸入，不經角色移動解算。輸出目錄內 dock.html 可逐格查看碰撞殼、裝飾表面、路線、事件與權威摘要。dock.json.gz 保存未簡化的回放狀態。A08 的 a08.svg 顯示雨中旗布與髮束取樣。這些檢視圖均由已提交資料繪製。

驗收輸出位於每次新建的 .runtime/m17/識別碼/。report.json 包含執行檔摘要、平台、數值與錯誤。每個後端保留 requests.jsonl、frames_*.json.gz、執行實例與版本快照。逐域 p50、p95、p99 單位為微秒，Windows peak working set 是同一原生宿主生命週期的峰值，包含其他案例與序列化。debug、audit 與整合遊玩效能不可互相代用。

## 已知邊界

本版未實作任意網格斷裂、通用剛柔雙向耦合、自碰撞、三維自由流場、離線精算烘焙及 GPU 粒子。選配 debris 持續推進已解連的獨立單片，未支援動態複合碎塊。M12 可將破壞事件傳入 dynamic.fractures。事件列出路徑與光照等失效範圍，實際下游快取更新另由接收端驗收。audit 可檢查同演算法重播，不能證明另一套獨立物理演算法也通過。玩家實際操作另見[雨天碼頭](M17_PLAYER.md)。連線同步與多硬體驗證不包含在獨立驗收結果。
