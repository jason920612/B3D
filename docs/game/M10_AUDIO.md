# M10 海島音訊與離線混音

[音訊規格](AUDIO.md) 的本次實作在 [game/play/audio](../../game/play/audio)。只有 Windows 視窗玩家要求開啟 WinMM `waveOut`。遊戲進程逐步混音，裝置讀固定的八個緩衝區。無聲模式也會推進播放游標、字幕與混音，沒有裝置時保留錯誤碼，120 步後重試。Linux 可用無聲後端和離線渲染。裝置狀態、音量和播放成敗不會寫入玩法摘要。

## 音源與座標

若平台提供獨立音訊介面，在第一步前呼叫 `Island::set_output` 可替換輸出。回呼每步收到 1,600 個浮點值，依左、右排列。輸出端須在回呼內複製資料且避免等待。回傳成功時後端標記為 `external`，失敗當步標為 `null` 並累加 `device_failures`。下步會繼續嘗試送出。

`bank.cpp` 的非音樂脈衝、風、雨、腳步、引擎、開門、配電盤、啟動與塔燈音效都是原創程序音效，隨程式建置，無需下載媒體。朝向 +X 時 +Y 在左。聲像取右向量內積，用等功率曲線分配。距離增益為參考距離除以實際距離，最高 1，另有線性遠端淡出。塔燈用 M9 在同期海島碰撞幾何上做有限射線檢查，遮擋時經過 960 個樣本降到 0.25。離線聽者可指定 `occlusion`，以播放鍵對應 `blocked`、`clear` 或 `unknown`。未知時保留最近狀態三步，再回中性並累計降級。

## 編輯與重播

建置含 assets、physics、play 的原生程式。透過 CLI 的 schema 或協議 1.0 呼叫下表操作。每個資產 ID 有自己的版本鏈，未建立的來源從 `builtin` 開始。原生執行目錄由工作空間與分支隔離。

| 操作 | 目標與參數 | 回傳 |
|---|---|---|
| `game.audio.read` | 資產，選填 `revision` | 來源圖、PCM 摘要、波形和提供者 |
| `game.audio.plan` | 資產，建議外層帶 `base_revision`。參數 `changes` 使用 JSON Merge Patch | 預先驗證解碼器、片段、路由與循環，回傳 `plan_id`、差異 |
| `game.audio.apply` | 資產，`plan_id` | 核對資產和來源版本後原子發布，仍可讀回舊版本 |
| `game.audio.preview` | 資產，可帶 `plan_id`、`write_wav` | 波形電平、事件和樣本統計 |
| `game.audio.render` | 資產，選填 `revision`，其他欄位同預覽 | 每次輸出獨立 48 kHz 雙聲道 PCM16 WAV 與 PCM 摘要 |
| `game.audio.mix` | 試玩實例，`gain_db`、`mute`、`voice_budget`、`target_tick` | 計畫生效步及樣本位置，僅保留最後一份偏好 |
| `game.audio.inspect` | 試玩實例 | 監聽設定及最近保存的播放狀態，無資料時標明 `not_sampled` |

離線渲染的 `parameters` 範例。區間左閉右開，每步 800 個立體聲取樣幀。較早事件會先暖機，首個非零取樣幀相對輸出檔起點。

```json
{
  "start_tick": 0,
  "end_tick": 60,
  "block_frames": 512,
  "events": [
    {"tick": 3, "event_id": "contact-1", "cue_id": "pulse", "position_m": [0,1,0]},
    {"tick": 6, "play_key": "hum", "cue_id": "repair", "position_m": [2,0,0]},
    {"tick": 42, "play_key": "hum", "sequence": 1, "op": "stop"}
  ],
  "listeners": [
    {"tick": 0, "position_m": [0,0,0], "yaw_rad": 0},
    {"tick": 20, "occlusion": {"hum":"blocked"}}
  ]
}
```

同一播放鍵的命令序號遞增。起始命令省略 `op` 時採 `start`。可用 `update` 修改位置和增益，預測播放帶 `predicted: true` 並以 `confirm` 或 `retract` 收束。相同命令重送只處理一次，相同鍵和序號但內容不同會回 `IDEMPOTENCY_CONFLICT`。

在 `changes.cues` 下以 ID 新增有授權的 PCM16 WAV。欄位為 `wav_hex`（整份檔案的小寫十六進位）、`license`、`bus`，可加 `begin`、`end`、`fade_in`、`fade_out`、`loop`、`gain_db`、`priority`、`reference_m`、`fade_m`、`cutoff_m` 和 `caption`。接受 8–192 kHz，單聲道做空間化，雙聲道保留原聲像。以線性重取樣轉換，再以 48 kHz 幀編輯。單段常駐 60 秒、總計 120 秒，離線渲染上限 3,600 步。自訂圖供預覽和渲染，海島玩家仍使用內建音庫。

## 驗證範圍

```powershell
ctest --test-dir .runtime/game/build -R '^m10_audio_test$' -V
python scripts/check_m10_audio.py .runtime/game/build/b3d-game.exe
```

MSVC 19.44 x64 直接編譯執行 `test.cpp`、`bank.cpp` 和 `mixer.cpp` 的結果如下。第二個指令另測來源版本、循環依賴、未授權素材、缺解碼器、預覽、PCM16 匯入和發布，需整合建置。

| 項目 | 已量測 |
|---|---|
| AUD-01 | 左、中、右分別為 (0.5, 0)、(0.353553, 0.353553)、(約 0, 0.5)。距離比 0.5，遮蔽比 0.25，未知狀態持有、解除、反向聽者通過 |
| AUD-02 | 第 3 步脈衝從第 2,400 幀開始，共 5,600 幀。區塊 113 和 2,048 的整份 WAV 位元組相同 |
| AUD-03 | 兩份混音器互相隔離，單聲道預算下虛擬來源繼續前進，撤回淡出、確認重送與命令衝突通過 |
| AUD-04 部分 | 隔離測試直接呼叫 `audio::operation`，用 M6 原生檔案與雜湊實作執行 `check_m10_audio.py`。WAV 匯入、剪輯範圍、事件重送、版本衝突、無效來源、預覽與發布通過。這項測試未經完整宿主分派，也未測試執行中實例 |

上述命令測試的左側脈衝取樣幀為 800，總長 3,200 幀。兩次混音的 PCM SHA-256 同為 `8468ebc2577370f696be0e9a82326cb4338722903af235774113459c83c24b57`。另以 `python scripts/check_m10_audio.py .runtime/m10/check/b3d-game.exe` 經 Windows 完整原生宿主重跑，取樣幀、總長及摘要一致。本機 CLI 的 `capabilities --json` 可列出七個音訊操作。

尚未驗收實體播放與拔插、實際欠載計數、無聲和實體遊戲摘要比較、長音串流、多人回捲、效果鏈、側鏈、跨版本播放遷移與編輯器往返。上述結果僅證明混音基線。
