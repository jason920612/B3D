# M8　從 Blender 到固定版本的試玩

每次匯入都保存一個新來源版本。同步提交只前進創作版本。編譯完成才發布世界的清單，已在執行的實例仍持有原來的摘要。以下步驟在新的工作空間進行。先準備一個可讀取的場景檔，或依 [M5 燈塔](../M5_START.md) 建立自己的副本。

## 匯入與編譯

從專案根目錄建置 Windows x64 執行器。只需驗證靜態包時可用 `-Modules assets -Headless`。試玩另需 play 及其依賴，完整建置可直接執行 `./scripts/build_game.ps1`。

```powershell
$ws = Join-Path $env:TEMP ("b3d-island-" + [guid]::NewGuid().ToString("N"))
./b3d.cmd workspace init island --path $ws --json
./b3d.cmd game asset import --workspace $ws --target lighthouse --format blend --path "D:\art\lighthouse.blend" --idempotency-key import-1 --json
./b3d.cmd game asset inspect --workspace $ws --target lighthouse --json
```

把 `path` 換成來源檔。相對路徑從工作空間解析。多場景檔用 `--scene` 指定 Blender 內的場景名稱，`--target` 是工作空間中的資產 ID。重匯需要新的冪等鍵和 `base_revision`。既有 M2 城市可用 `format=blend`、`collab_scene` 和 `collab_revision` 代替 `path`，固定 `collab.status` 所見的協作日誌截止點。匯入時合成一次，存在未解決衝突時停止。

已登錄的 M3 場景也可用 `studio_scene` 和 `studio_revision` 代替 `path`。系統會核對原生檔摘要，讀取建立時的引擎鎖及工具來源。調整生成物時，遊戲端覆寫會依物件永久 ID 重套，重建後缺少對象時保留已發布版本並回報衝突。

以下為 `game.asset.compile` 的協議範例。將兩個版本替換為匯入回覆 `result.items[].revision`。對多來源的物件使用 `資產ID::原物件ID`，單一來源保留原 ID。可在每筆來源附加 `transform`，按列展開 4×4 矩陣，作用於來源最上層物件。

```json
{
  "protocol":"1.0",
  "request_id":"build-1",
  "operation":"game.asset.compile",
  "targets":["island"],
  "parameters":{
    "sources":[
      {"asset_id":"lighthouse","revision":"填入燈塔版本"},
      {"asset_id":"harbor","revision":"填入港口版本"}
    ],
    "platform":"windows-x64",
    "quality":"full"
  },
  "options":{"idempotency_key":"build-1"}
}
```

- 先用 `estimate=true` 預估體積和重用清單。預估會在記憶體產生未命中項目，避免預估值和真正資料塊不符。提交時換用新鍵。`private=true` 只輸出固定包，不切換世界最新清單。
- `quality=base` 保留原始細節。`full` 另產生三角形抽樣預覽，以及經 Pillow 處理的 PNG 紋理分級。抽樣預覽可能有孔洞，不供碰撞使用。`proxies` 可指定 `[{"entity_id":"lighthouse::tower","shape":"box"}]` 或 `mesh`。
- 冷建及增量建置回報每塊的 `digest`、`bytes`、`elapsed_ms` 與 `reason`。峰值 `peak_python_bytes` 只涵蓋 Python 追蹤的配置。超出 `storage_bytes`、資料損壞或取消時保留上一個世界清單。包大小上限 256 MiB。
- 發布至新目錄時指定 `release=true` 及 `package_path`。須在匯入時確認每個來源有發布權，設定 `authorized=true`。攜出目錄只含指定版本的索引與資料塊，執行檔另備。創作端保留原始檔和反向來源映射。原生 `game.asset.verify` 使用世界目標及 `manifest_digest`，會核對格式、能力、內容摘要、階層和網格索引。

## 編輯和試玩

以 `game.play.start` 指定世界、`manifest_digest` 和 `mode`。取得 `instance_id` 後，僅對想跟隨的實例執行 `game.play.update`，指定新摘要和未來的 `target_tick`。若網格、代理、父子關係或遊戲元件不相容，改開新實例。停止使用 `game.play.stop`。回寫需另經 `game.play.capture` 提案及 `game.edit.sync` 提交。

詳見 [原生交換](M08_BLEND.md)、[glTF 與 USD](M08_EXCHANGE.md)、[同步](M08_SYNC.md)、[Blender 互動](M08_GUI.md) 和[驗收範圍](M08_RESULTS.md)。
