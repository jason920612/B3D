# M6–M20 遊戲 CLI 操作目錄

**本頁記錄原設計。** 已實作的子集與新增操作請對照[各階段實測](README.md)。 本頁列出遊戲引擎預定提供的操作。現行套件的可用項目以本機 `capabilities` 回覆為準。沿用 [B3D CLI](../CLI_SPECIFICATION.md)、[操作協議 1.0](../COMMAND_PROTOCOL.md)、[封包結構](../../schemas/protocol.schema.json)與[共用契約](CONTRACT.md)。既有 `world.build`、`engine`、`scene`、`physics` 等命令維持原語意。

## 入口與探索

使用 Jetty 獨立編輯器時，直接從任意目錄呼叫[隨附的創作 CLI](M20_JETTY_CLI.md)。先用 `capabilities --json` 查詢此版本，再用 `schema game.asset.compile --json` 取得操作參數。[雙世界範例](../../examples/jetty/two_worlds.py)示範以 `execute --stream` 讀入多筆請求，再以一筆批次任務並行編譯不同世界。

已解壓 Inlet 四產品套件時，可從[離線 CLI 目錄](M20_CATALOG.md)查詢六個入口。先用 `--compact` 列出操作，再用 `--operation game.asset.compile` 取得創作 CLI 的單項參數規格。每份結果都附有查詢時的工作目錄和命令參數，方便另一個 AI 接手。該工具固定 Inlet 索引，不能用來驗證 Jetty。

任意能建立子程序的 AI 可按下列方式取得能力、型別與範例。所有結果須能寫成 UTF-8 JSON。操作的可用狀態隨建置、工作模式、設備、版本及實際權限而變。收到「已登錄但不可用」的項目時先讀原因。離線缺 GPU 時仍可列舉操作並執行純模擬。

```powershell
b3d capabilities --json
b3d search "射線" --json
b3d schema game physics query --json
b3d examples game physics query --json
b3d help game physics query --json
```

- 每個公開操作登錄一次，產生三段 CLI 命令、點分操作名、參數旗標、目標類別與基數、輸入輸出 schema、讀寫範圍、前置版本、權限、單位與範例。已載入的可替換模組與擴充沿用同一介面。GUI 送出同一請求，不能藉 GUI 焦點補齊未指定的目標。
- CLI 解析器須支援三段詞，保留既有一段與兩段命令。例 `b3d game runtime step` 對應 `game.runtime.step`。`--expected-tick 0` 映至整數 `parameters.expected_tick`。字串、數字、布林、物件與陣列由操作 schema 決定，複合值可用 JSON 封包避免 shell 跳脫差異。
- `--workspace`、`--branch`、`--base-revision` 與可重複的 `--target` 分別映至外層欄位。僅 `async`、`atomic`、`idempotency_key`、`limit`、`cursor` 可進入 `options`，每一項另須被操作允許。其餘業務參數放在 `parameters`。無參數送空物件。禁止空目標陣列。全域操作省略 `targets`。
- `b3d execute --file request.json` 或 `b3d execute --stdin` 一次提交一個完整請求。`b3d execute --stream` 逐行收發，以 `request_id` 配對，可亂序。具有前後依賴的請求要等前項提交成功再送出。進度與診斷寫 stderr，大型快照、音訊、畫面與建置結果以產物參照傳回。

## 依里程碑查詢

每個反引號內是一個獨立操作名。此處列出最早提供的階段及一條代表工作流。各章定義完整語意、單位、降級及驗收。表內「世界」「實例」「場景」分別指 `world_id`、運行中的 `instance_id`、來源 `scene_id`，皆以穩定 ID 傳入 `targets`。實例內的 `entity_id`、相機及玩家等由參數指定。渲染平面內的像素編號必須先查回該快照的映射。

| 階段 | 操作 | 目標與代表流程 |
|---|---|---|
| [M06](M06.md) | `game.runtime.create`、`game.runtime.step`、`game.runtime.inspect`、`game.runtime.stop` | create 以世界與 fixture 或產物建立獨立實例。以實例為目標推進指定步數、檢查指定 tick、停止並回收 |
| [M06](MODULES.md) | `game.snapshot.save`、`game.snapshot.restore`、`game.replay.verify`、`game.module.inspect`、`game.module.plan`、`game.module.apply` | 固定實例快照，驗證輸入流，對有指定作用域的模組鎖先規劃再套用，回報首次分歧或切換版本 |
| [M07](M07.md) | `game.render.probe`、`game.shader.build`、`game.render.capture`、`game.render.window`、`game.render.inspect` | 探測裝置與建置著色器。以世界為目標管理視圖，按世界、實例、tick、相機取得彩圖和深度，檢查各視角結果 |
| [M08](M08.md) | `game.asset.import`、`game.asset.compile`、`game.asset.inspect`、`game.asset.export` | 以場景或資產為目標，查詢缺件及損失，按平台編譯或匯出副本 |
| [M08](M08.md) | `game.blender.attach`、`game.blender.detach`、`game.edit.sync`、`game.edit.resolve` | 以場景為目標。背景或互動連接，拉取差異、提出修改、解決衝突、重新驗證後提交 |
| [M08](M08.md) | `game.play.start`、`game.play.capture`、`game.play.stop` | 世界與 manifest_digest 啟動遊玩。對實例選取欄位產生回寫提案，停止預設保留來源。M10 增加模式、劇本與種子 |
| [M09](M09.md) | `game.physics.configure`、`game.physics.intent`、`game.physics.query`、`game.physics.inspect` | 對實例指定物理設定與生效步，提交角色或力學意圖，在已提交步查射線、接觸與能量 |
| [M10](M10.md) | `game.graph.read`、`game.graph.plan`、`game.graph.apply`、`game.player.observe`、`game.player.bind`、`game.input.submit` | 以來源資產編輯玩法、腳本、輸入及介面。以實例觀察玩家、綁定控制器與提交動作，按序號查裁決 |
| [M10 音訊](AUDIO.md) | `game.audio.read`、`game.audio.plan`、`game.audio.apply`、`game.audio.preview`、`game.audio.mix`、`game.audio.inspect`、`game.audio.render` | 以資產規劃、套用與預聽。以實例套用聽者混音、檢查播放事件與輸出指定區間 |
| [M11](M11.md) | `game.material.compile`、`game.lighting.validate` | 世界中按 material_ids 與設定檔編譯，逐場景記錄誤差。沿用 M07 擷取 lit 畫面和檢查像素 |
| [M12](M12.md) | `game.world.plan`、`game.world.build`、`game.world.inspect`、`game.world.merge`、`game.world.stream`、`game.world.sample` | 世界按分區預估、建置、查詢或合併。以實例指定串流來源與預算，於指定位置及 tick 取樣 |
| [M13](M13.md) | `game.animation.capture`、`game.animation.compile`、`game.animation.play`、`game.animation.inspect`、`game.animation.ragdoll`、`game.cinematic.control` | 以資產容器擷取並編譯。對實例驅動指定角色、查骨架、轉交剛體或控制鏡頭序列 |
| [M14](M14.md) | `game.npc.compile`、`game.nav.build`、`game.npc.control`、`game.npc.inspect`、`game.nav.path`、`game.crowd.configure` | 以資產容器編譯行為圖和分區導覽。以實例查路徑、控制與檢視角色、設定群體策略 |
| [M15](M15.md) | `game.net.start`、`game.net.join`、`game.net.leave`、`game.net.inspect`、`game.net.transfer`、`game.net.stop`、`game.net.test`、`game.net.replay` | 以實例管理連線、移交玩家、重播網路情境。玩家動作仍由 game.input.submit 提交 |
| [M16](M16.md) | `game.render.stream`、`game.render.reference`、`game.render.compare` | 在同一世界和視圖版本下依相機路徑串流，指定採樣數及種子產生參考影像，按產物和指標比較 |
| [M17](M17.md) | `game.effects.configure`、`game.effects.trigger`、`game.effects.inspect` | 按實例設定系統與預算，指定實體、步與序號觸發事件，檢查結果及降級 |
| [M18](M18.md) | `game.editor.open`、`game.editor.plan`、`game.editor.apply`、`game.editor.undo`、`game.editor.redo`、`game.editor.parity`、`game.editor.layout`、`game.editor.inspect`、`game.editor.recover` | 以世界選編輯入口、計畫、套用、撤銷、重做及核對功能。以 editor_session_id 管理佈局、查詢及復原 |
| [M19](M19.md) | `game.trial.plan`、`game.trial.run`、`game.trial.inspect`、`game.trial.compare` | 以世界集合、策略、種子及預算產生計畫。以 trial_plan_id 執行，以 trial_id 檢查或配對比較 |
| [M19](M19.md) | `game.research.source`、`game.research.patch`、`game.research.plan`、`game.research.build`、`game.research.validate`、`game.research.inspect`、`game.research.promote`、`game.research.rollback` | 按建置 ID 讀取鎖定來源、產生補丁及實驗計畫。以 research_plan_id 隔離建置，依 build_id 驗證、追查紀錄及切換通道 |
| [M20](M20.md) | `game.release.plan`、`game.release.build`、`game.release.verify`、`game.release.inspect`、`game.release.promote`、`game.release.rollback` | 同組世界鎖定產品與平台，計畫、建置、驗證、查詢。以 release_id、通道與預期世代發行或回退 |
| [M20 安裝](M20.md) | `game.install.inspect`、`game.install.update`、`game.install.rollback`、`game.install.remove` | 隨包工具以安裝 ID 操作。首裝 update 以可寫的安裝根 ID 為目標並指定產品、平台與 release_id，expected_release_id 為 null |

## 封包推演

以下每一個 JSON 區塊均代表一個封包。ID 和版本均為假設值，實際呼叫應從前一步回覆取得。各例只描述未來的操作結果，與目前套件功能分開驗收。

### 平行推進兩個世界

先用 M06 內建計數器，在既有兩個世界各建一個實例。共用相同種子和步長，保存各自的版本鎖。

```json
{
  "protocol": "1.0", "request_id": "make-01",
  "workspace": "./coast", "branch": "main", "base_revision": "rev-12",
  "operation": "game.runtime.create", "targets": ["world-island", "world-city"],
  "parameters": {"fixture": "counter", "seed": 17, "step": {"numerator": 1, "denominator": 60}},
  "options": {"idempotency_key": "coast-two-runs-01"}
}
```

假設兩個實例 ID 為 run-a 與 run-b，起點均為 0。以下旗標和封包等價，擇一提交。

```powershell
b3d game runtime step --workspace ./coast --branch main --target run-a --target run-b --ticks 60 --expected-tick 0 --idempotency-key coast-step-01 --async --json
```

```json
{
  "protocol": "1.0", "request_id": "step-01",
  "workspace": "./coast", "branch": "main",
  "operation": "game.runtime.step", "targets": ["run-a", "run-b"],
  "parameters": {"ticks": 60, "expected_tick": 0},
  "options": {"async": true, "idempotency_key": "coast-step-01"}
}
```

```json
{
  "protocol": "1.0", "request_id": "step-01", "success": true,
  "result": {"task_id": "task-81", "status": "queued"}
}
```

受理後另一個終端可用 `b3d task get task-81 --workspace ./coast --json` 續查。依[任務狀態](../PARALLEL_EXECUTION.md)等候終態，逐實例核對提交步數及終點。若回覆中斷，重送相同內容與冪等鍵取得原任務。若某實例只提交 37 步，先查已提交快照與輸入，再用新鍵明確指定從 37 步補到 60。其他已到 60 的實例不重跑。

第二位操作者以新鍵要求 run-a 從 0 再走 60 步，若當下已到 60，須拒絕並保留當前狀態。代表性失敗封包如下。

```json
{
  "protocol": "1.0", "request_id": "step-02", "success": false,
  "error": {
    "code": "REVISION_CONFLICT", "message": "實例已推進，請重新讀取狀態。",
    "retryable": false, "details": {"instance_id": "run-a", "expected_tick": 0, "actual_tick": 60}
  }
}
```

### 同一時刻的碰撞與畫面

改用具有碰撞殼及相機的燈塔遊戲實例 run-p，地板位於 z=0，指定射線下方無其他物件。先用 M09 查詢已保留的第 60 步快照。完整資料下預期最近地板距離 2 公尺。缺區可能影響結果時應回 unknown。快照已過期時回 NOT_FOUND，禁止改讀最新步。

```json
{
  "protocol": "1.0", "request_id": "floor-01",
  "workspace": "./coast", "operation": "game.physics.query", "targets": ["run-p"],
  "parameters": {
    "tick": 60, "channel": "collision", "exclude": [],
    "queries": [{
      "query_id": "floor", "kind": "ray", "mode": "closest",
      "origin_m": [0, 0, 2], "direction": [0, 0, -1], "t_min_m": 0, "t_max_m": 4
    }]
  }
}
```

用 M07 擷取同一步。外層固定世界，內層指定實例和相機。要與上例對照，將相機設在同一起點，正對地板，近遠面涵蓋地板，採相同幾何及遮罩，讀取零起算像素 (320,180)。此例中心視線重合，深度也應為 2 公尺。斜向射線需先按 [M07 投影規則](M07.md)換算，亮度與能量另由 [M11](M11.md) 驗證。

```json
{
  "protocol": "1.0", "request_id": "view-01",
  "workspace": "./coast", "operation": "game.render.capture", "targets": ["world-island"],
  "parameters": {
    "views": [{"world_id": "world-island", "instance_id": "run-p", "tick": 60, "camera_id": "camera-floor"}],
    "width": 641, "height": 361, "planes": ["color", "depth_m", "instance_id"]
  },
  "options": {"async": true}
}
```

### 從編輯到發行

1. 依 [M18 編輯範例](M18.md)提出有版本的編輯計畫。對同一組世界提交原計畫並等 M08 編譯成功，鎖定新清單。在新實例執行 [M10 玩家輸入範例](M10.md)，按目標步、序號和玩家核對遊戲事件。僅在使用者要求保留遊玩變更時，經 game.play.capture 及 game.edit.sync 回寫。
2. 按 [M19 多世界試玩範例](M19.md)得到兩份獨立計畫。以下示範將兩份計畫交給同一個調度器。分別查試玩結果，版本或條件不同的資料不得併為同一組比較。

```json
{
  "protocol": "1.0", "request_id": "trial-01",
  "workspace": "./coast", "operation": "game.trial.run",
  "targets": ["trial-plan-a", "trial-plan-b"], "parameters": {},
  "options": {"async": true, "idempotency_key": "coast-trial-01"}
}
```

3. 另以兩個世界建立 M20 發行計畫，入口設在小島。計畫與建置、驗證、切換分開。須讀取各平台與產品的驗證紀錄，正式切換還需當前通道版次和發布授權。

```json
{
  "protocol": "1.0", "request_id": "release-01",
  "workspace": "./coast", "branch": "main", "base_revision": "rev-15",
  "operation": "game.release.plan", "targets": ["world-island", "world-city"],
  "parameters": {
    "entry_world_id": "world-island", "products": ["player", "server"],
    "platforms": ["windows-x64", "linux-x64"]
  },
  "options": {"idempotency_key": "coast-release-plan-01"}
}
```

## 跨階段驗收

| 編號 | 操作與通過條件 | 保存證據 |
|---|---|---|
| CLI-A01 | 每階段從空白用戶端列舉新操作，以 schema 查出目標、必要參數、單位、權限、可選模式、影響範圍及輸出。比對公開 GUI 動作、CLI 與模組登錄，缺項須列出 | 能力清單、差異、實際版本 |
| CLI-A02 | 在等價隔離副本中以旗標、檔案、stdin 送相同操作，正規化請求與可觀察效果一致。送入未知參數、額外外層欄位、重複目標或錯誤型別，拒絕且無寫入 | 正規化請求、回覆、退出碼與前後摘要 |
| CLI-A03 | 任務提交後斷線重接，同鍵同內容只受理一次。同鍵改內容回 IDEMPOTENCY_CONFLICT。混合批次的成功項保留，續做只處理未完成項 | 任務日誌、各目標終態及提交次數 |
| CLI-A04 | 兩個操作者共用世界，分開運行實例，驗證過期步拒絕、來源版本衝突、無授權寫入拒絕及讀取範圍。無桌面時仍可執行純資料操作 | 目標及實例映射、錯誤碼、事件游標與來源差異 |

錯誤及退出碼沿用[協議定義](../COMMAND_PROTOCOL.md)。驗收要同時記錄程序退出碼、封包 success、非同步任務終態及領域判定。例如玩家沒有鑰匙而無法開門，讀取該裁決的命令仍可成功。
