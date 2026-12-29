# M2 整合邊界

三個工作項目共用 M1 的本機工作空間、協議及引擎。目標是同一座城市可由不同用戶端開啟，保留人工編輯、共享資產和獨立版本，並可從同一 CLI 協調大量工作。

## 入口與責任

| 項目 | 模組入口 | 驗收 |
|---|---|---|
| P06 | b3d.collab.dispatch | A04，兩個 CLI 操作者與一個 Blender 工作階段，非衝突更新共存、同欄衝突保留兩份、解決與局部撤回 |
| P07 | b3d.batch.dispatch | A09，大於頁面與派送量的工作集合、獨立與原子提交、取消與重試、可觀察預算 |
| P08 | b3d.assets.dispatch | A13，兩場景引用同一版資產，個別覆寫、追蹤更新、跨目錄完整及缺件匯入 |
| 通用 | b3d.core.dispatch | 解析 workspace 與 branch，委派操作到上列模組，統一版本與舊資料相容 |
| CLI | b3d.cli、discovery | 同一入口的 flags、檔案與 stdin、能力發現與使用說明 |

各分工入口參數為 (root: pathlib.Path, request: dict)，回傳未封裝的 result dict，錯誤使用 b3d.B3DError。request 為 1.0 協議，含 operation、parameters、可選 targets、options、base_revision。操作者標籤使用 parameters.actor，僅供辨識，權限沿用本機帳戶。操作清單由 CLI 負責人統一登錄。新增命令細節見各分工的 M2 專章。

## 共享資料與相依

- 使用同一份 SQLite 工作空間。新表各自冪等建立，保留舊工作空間資料。所有發布使用 store.transaction，已在交易中時沿用呼叫者的 connection。共同版本前進由 store 負責人提供方法。世界基準不可受無關工作影響。
- M1 已發行的 world_id 和 scene_id 是穩定身分。工作階段、編輯候選與資產綁定均需追溯來源。保留原始 .blend，任何衍生成果都須另寫，明列適用場景及來源版本。無法保證保留的變更必須阻止靜默覆寫。
- 多世界建置使用各世界自己的 plan_id。缺件、失效版本及取消須阻擋發布，atomic 整組都不發布。各組直接對齊計畫、建置及提交檢查的調用點。
- CLI 測試與各項示範使用各自隔離的臨時或新工作空間。可讀取 demo/city.blend 與 demo/workspace 來源，禁止對 M1 既有成果原地做測試。保留可驗收的報告於 demo/m2 分項目錄，標示真實 Blender 執行與替身測試的差異。
- Windows 本機外接 Blender 位於 .runtime/blender/blender.exe。背景輔助程序隱藏，不終止使用者本身的 Blender。無須安裝第三方服務或變更系統環境。
