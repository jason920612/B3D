# M13　角色動畫與過場實作

[規格與驗收條件](M13.md) · [動畫圖、IK 和角色移動](M13_MOTION.md)

## 操作

在原始碼根目錄以 PowerShell 建置。已有完整建置時可直接跑驗收。呼叫既有遊戲需包含 play 與其相依模組，單獨驗證動畫與物理時可使用第二種組態。

```powershell
.\scripts\build_game.ps1 -Modules assets,physics,play,animation
python scripts/m13_check.py --only timeline pose motion rag play
.\scripts\build_game.ps1 -Modules physics,animation -Headless -BuildDir .runtime/m13/check
python scripts/m13_check.py --exe .runtime/m13/check/b3d-game.exe
python -m unittest tests.test_m13_cli tests.test_m13_gltf
```

原生重現腳本每次建立隔離的暫存根目錄，輸出平台、登錄表、輸入產物與各情境量測至 `.runtime/m13/results.json`。可用 `--only timeline` 等單項執行，搭配 `--output` 避免覆寫舊報告。腳本直接走遊戲宿主 protocol 1.0，CLI 範例與 glTF 匯入另以 Python 測試。驗收不會修改原始專案。使用 `inspect` 的 `channels=["graphics","sockets"]` 會建立 D3D11 裝置並執行另一路徑的形變與蒙皮，回讀頂點與 CPU 比較。硬體不可用時嘗試 WARP 並在 `backend` 說明，通常的權威取樣不會建立圖形裝置。

以 `b3d help game animation compile` 和 `b3d help game cinematic control` 查詢參數。以下是以既有工作空間執行的最小例子。

```powershell
$ws = '.\first-studio'
$q = @{
    protocol = '1.0'
    request_id = 'guard-build'
    operation = 'game.animation.compile'
    workspace = $ws
    targets = @('guard')
    parameters = @{
        skeleton_ref = @{ bones = @(@{id = 'root'}) }
        clip_refs = @(@{ timebase = 30; samples = @(@{bones = @{root = @{translation = @(0,0,0)}}}) })
        binding_ref = @{}
        graph_ref = @{duration_ticks = 4; markers = @(@{tick = 2; id = 'step'})}
    }
}
$built = $q | ConvertTo-Json -Depth 20 -Compress | .\b3d.cmd execute --stdin --json | ConvertFrom-Json
$q.targets = @('preview-a')
$q.operation = 'game.animation.play'
$q.request_id = 'guard-start'
$q.parameters = @{entity_ids = @('guard'); tick = 0; graph_digest = $built.result.items[0].graph_digest; action = 'start'}
$q | ConvertTo-Json -Depth 20 -Compress | .\b3d.cmd execute --stdin --json
$q.operation = 'game.animation.inspect'
$q.request_id = 'guard-check'
$q.parameters = @{entity_ids = @('guard'); tick = 2; channels = @('bones','sockets')}
$q | ConvertTo-Json -Depth 20 -Compress | .\b3d.cmd execute --stdin --json
```

### 資產與動捕

- `capture` 及 `compile` 是持久任務，支援 `--async`。參照可用內嵌 JSON、`{"file":"take.json"}`、已封存的 SHA-256 摘要，或 M8 固定版 `{"asset_id":"guard","revision":"…","entity_id":"body","component":"skeleton"}`。M8 元件取自 `nodes[entity_id].components.animation[component]`，骨架、片段與形變由動畫模組編譯。每個分支的動畫產物依內容定址，跨角色共享唯讀資料。
- `capture` 以 `source_ref.samples[].seq` 排序、去重，`late` 標記逾期。輸入的 `timestamp`、`confidence` 和 `space` 保留在原始紀錄。校正接受 `scale`、`offset_s`。缺樣依 `gap_policy.max_gap` 與 `long_gap=hold|reject` 處理。重匯時傳入 `previous_take` 摘要，依序號合併 `overrides`。來源 `disconnected=true` 或拒絕的長缺口只封存，編譯拒絕不完整的 take。實作接收檔案與裝置已輸出的樣本，未接即時裝置驅動。
- `compile` 亦可給 `{"gltf":{"path":"guard.glb","skin_index":0,"animation_index":0}}`。以 M8 讀取 glTF / GLB，保留關節索引、來源時間點與 LINEAR、STEP、CUBICSPLINE 語意，重取樣至 60 Hz。限剛性平移旋轉、每頂點最多四個權重，未支援任意縮放和稀疏關節或逆綁定。原生編譯以原始精度保存軌道，沒有有損壓縮器。
- `binding_ref.required`、`optional` 以骨 ID 指定，`map` 為目的骨到來源骨，`leg_ratio` 縮放根位移。臉部 `face_ref.channels` 每項可指定 `target, neutral, min, max, priority, bone, rotation`。同時保留飽和、衝突與未映射清單。角色播放期間拒絕換圖，須先停止再重新啟動。未支援熱遷移表。

### 實例與權限

- `play-…` 目標沿用 M10 實例和存檔鎖，未來 tick 的操作回 `scheduled`，由遊戲步進執行。其餘名稱為隔離預覽，首次 start 或過場 play 建立。預覽以 `inspect` 前推，每次最多 36,000 tick。過去 120 個 tick 可查，逾期回 `NOT_FOUND`。預覽 `rollback=true` 可回復角色、接觸鎖與事件游標，保留已呈現的通知鍵。遊戲實例拒絕預覽跳轉與回滾。
- `sequence_ref` 包含 `duration_ticks` 和 `tracks`，每軌為 `{"channel":"camera","keys":[{"tick":0,"value":"wide"}]}`。角色軌另附 `slot` 並在 play 以 `bindings` 對應實體。以固定 1/60 秒前進，使用不晚於目前時間的最後一個鍵。pause 後以相同綁定 play 繼續，seek 僅重取樣隔離預覽軌道。skip 與自然結束產生一次 `cinematic.complete`，stop 不提交結尾；兩者均釋放軌道並復原相機與輸入。相機、字幕與聲音鍵提供給消費者，未驗證所有視窗端實際播映。
- `ragdoll` 的 fall 以相鄰姿勢估速，`event_id, impulse_ns, point_m, already_sampled` 控制偏心衝量。recover 驗證 M9 障礙掃掠和支撐。使用球形身體及骨長約束，`floor_z_m` 為地面高程，`partition_ready` 和 `support` 由呼叫端提供。未接跨角色反力與自動分區查詢。

## 驗收狀態

Windows x64 10.0.26200，MSVC 19.44，Release，60 Hz。獨立 `animation,physics` 無視窗建置的四組情境通過，完整遊戲建置的五組情境亦通過。原始結果分別存於 `.runtime/m13/confirmed.json` 和 `.runtime/m13/integrated.json`。CLI 契約與 glTF 匯入六項測試通過，另以臨時工作空間經 Python 遊戲橋接執行 capture、compile、play、inspect，確認前兩項取得 task_id，查回角色使用同一 graph_digest。原生報告的 `pose.evidence.take_digest` 為 `b090085985dfccbcd60448bae8b15266783e92d6b9ff2253f338b111b93fe604`，過場測試的 `asset.graph_digest` 為 `00944e7c43b9773790238755e251934cfc945656ea711ed0a7a1944ac58a0530`。

| 條目 | 可重現情境 | 已驗證範圍 |
|---|---|---|
| M13-A01 | `--only pose` | 30 Hz 來源漏 1 筆補值、漏 6 筆保留前值，重匯後眉形 0.8。兩位守衛各量 20 個接觸 tick，世界空間足滑最大 2.23 × 10⁻¹⁶ m。 |
| M13-A02 | `--only motion` | 平台上切換 IK 末端跳動 0 m，超距殘差 0.77889 m，兩段長度不變。撞牆受阻 0.05 m，移除後 X 僅前進 0.05 m。 |
| M13-A03 | `--only rag` | 原生宿主靜止 0 J、平台 1 J、偏心擊中 3 J，旋轉門在 0.222273 秒時阻擋，移除後於 tick 30 交還控制。 |
| M13-A04 | `--only timeline play` | 兩個隔離預覽中，A 跳至 9，B 保持 0。B 回復後 4 個通知鍵沒有重複，連續跳過結尾交易僅 1 次，相機與輸入均交還。另於 M10 燈塔遊戲排程角色與過場，確認 tick 3 臉部與相機生效、禁止線上跳轉，tick 4 連續跳過只送出一筆完成事件。 |
| M13-A05 | `--only pose` | 同一建置的 CPU 與 D3D11 硬體讀回共用權威掛點，兩者一致。兩個角色各抽一個頂點，最大誤差 4.78 × 10⁻⁸ m，缺骨版本拒絕且舊版留存。 |
| M13-A05 | [M7 骨架畫面](M13_SKIN_RENDER.md) | Windows D3D12、Vulkan 與無 M7 端在兩個世界的六組姿勢及掛點相同。12 張畫面共測 12,960 個 GPU 頂點，最大誤差 0.000243 mm。 |
