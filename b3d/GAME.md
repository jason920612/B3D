# 登錄遊戲 CLI 操作

每組命令建立一個 `b3d/game_commands_mXX.py` 或 `b3d/game_commands_mXX_topic.py`，公開 `COMMANDS` 字典，模組載入時只宣告契約。名稱不可重複。以下是示意，不會自動註冊。

```python
from .game_commands import FLAG, TEXT, UINT, native_operation, record

COMMANDS = {
    "game.sample.inspect": native_operation(
        "依實例和 tick 查詢指定樣本。",
        schema={"tick": UINT, "sample": record({"name": TEXT}, ("name",)), "verbose": FLAG},
        params={"tick": 0, "sample": {"name": "example"}},
        required=("tick", "sample"),
        target="instance", example_target="run-a", multi=True,
        result={"items": {"type": "array", "items": {"type": "object"}}}),
}
```

- `schema` 是參數欄位字典。未知欄位一律拒絕。`params` 為 CLI 與 JSON 的共用範例，範例值會推導缺少的型別。空參數可省略 `params`。每個 `required` 都應有範例。`constraints` 合入參數 schema，複合限制以 `validate_request(request)` 檢查，不合法時拋出 `B3DError("INVALID_ARGUMENT", "原因")`。此函式不得寫入或啟動執行檔。
- `target` 預設無目標。有目標時預設一個，`multi=True` 允許多個，`optional_target=True` 允許省略。保留整批送達宿主。`base_revision` 可為 `optional`、`required`、`forbidden`。`writes=True` 標示會變更狀態，預設唯讀。
- 預設 `runtime="game"` 使用 `.runtime/game/build/b3d-game.exe`，M7 與 M6 亦可退回各自原生建置。原生入口接受 `--root` 和一行協議 JSON。工作空間路徑會轉為持久識別碼，根目錄依分支隔離。支援的操作還須實作原生分派。探測能力由 `--registry` 提供。
- 如需 Python 處理，指定 `handler=execute`。函式 `execute(root, request)` 接受工作空間 Path 與完整請求，回傳結果 dict 或拋出 `B3DError`。可延遲匯入 `from .game import execute_native` 後用 `execute_native(root, request)` 呼叫原生宿主。純 Python 操作指定 `runtime="python"` 並提供 handler。登錄時避免匯入 CLI 或原生橋接造成循環。
- `persistent=True` 自動接受 `--async` 與 `--idempotency-key`，同步回覆原結果並附 `task_id`，非同步由獨立程序執行。兩者以相同任務識別碼作內部 request_id，可用 `task get` 續查。背景程序以相同工作空間、分支與權限執行，請用 root 解讀工作空間內路徑。工作空間尚未初始化時無法建立持久任務。預設 `persistent=False` 時同步直接執行。
- 驗收要比對 `examples` 產生的 CLI、JSON 與實際處理結果，並測試錯誤欄位送達前即拒絕。參考 [M7 登錄](game_commands_m7.py) 和 [CLI 測試](../tests/test_m7_cli.py)。
