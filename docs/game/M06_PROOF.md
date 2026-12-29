# M06-A05、A06　查詢、衝突及快照副本

[實測 JSON](M06_PROOF.json)可交給另一個程序核對。這輪使用 Windows x64、MSVC Release，以單一建置工作重編 [M6](M06.md) 核心，只執行 `ecs_test`、`graph_test`、`codec_test`、`store_test` 和連結同一份靜態庫的[觀測程式](../../tests/m6_proof.cpp)。未啟用渲染、外加模組或 Blender。報告保留測試輸出、來源及產物摘要，不包含電腦帳戶與絕對路徑。

## M06-A05

在 `M06-A05` 的 `initial`、`after_attach`、`after_delete`、`after_reuse` 檢查必要欄位 `counter` 和選用欄位 `lit` 的查詢。附加 `lit` 後原查詢視圖失效，重新查詢時只有 `tower` 帶此欄位。塔的 ID、槽位及世代均未變更。刪掉 `spawn/1` 後，`spawn/2` 重用槽 1，世代從 1 增至 2。

舊代碼寫入、先移除 `lit` 再建立父節點循環的同批操作、雙寫、讀寫及系統依賴循環都遭拒。各次拒絕前後的狀態摘要均為 `9526bcdf3b8cc22ed18baeb695b7e8ad41f415731992682e8b34245ca1a1d713`。衝突邊從實際例外訊息解析，雙寫為 `A → B`，讀寫為 `A → view`，欄位都是 `counter.value`。箭頭代表衝突診斷中的配對順序。加入明確依賴後實際執行順序為 `B → view → A`。

## M06-A06

第 60 步的 286 位元組快照帶有未知可選欄位 900，值為 `00f0ff02`。第 61 步在區塊落盤並驗證後、清單發布前觸發儲存層的故障注入點。新 ID 回傳 `NOT_FOUND`，只留鎖檔，無區塊或清單。這次驗證的是受控中斷，未測實際斷電。

另從第 60 步原檔製作兩份獨立副本，為每份建立與其位元組相符的外層清單，讓解碼器實際判讀內部格式。下列位置均從零起算。

| 副本 | 改動 | 原生讀取錯誤 |
|---|---|---|
| `truncated` | 截去第 143 位元組起的內容，保留前 143 位元組 | `length`，內部長度欄位位於 16 |
| `incompatible` | 第 117 位元組加上必要旗標，更新內層摘要 | `unknown_required`，欄位 900 的起點為 114 |

每次失敗後另開一個原生程序讀回原版快照及目前已提交狀態，三次皆為第 60 步。重新編碼所得檔案摘要皆為 `1b22b14be0b164e185d2cc1113d26e25eb69c8b336fe8ac7e25d6c72b5b7017b`。可用 `bytes.fromhex` 還原 `M06-A06.original_hex` 與 `copies` 各項的 `block_hex`，計算 SHA-256 並與各自的 `manifest.digest` 核對。

## 重跑

從倉庫根目錄以 PowerShell 7 執行。需要 [M6 建置工具](M06_START.md)及 Python 3.11 以上。請只指定自己建立並信任的建置目錄。

```powershell
$dir = ".runtime/m6/proof-" + [guid]::NewGuid().ToString("N").Substring(0,8)
& ./scripts/build_m6.ps1 -EnvironmentOnly
& ./scripts/build_m6.ps1 -BuildDir "$dir/build" -ConfigureOnly
python -B -X utf8 scripts/m6_proof.py --build "$dir/build"
if ($LASTEXITCODE) { throw "M6 proof failed" }
```

[驅動程式](../../scripts/m6_proof.py)會印出新的測試目錄，完成所有核對後才建立 `report.json`。四份原始輸出在同目錄的 `*.log`，副本及清單在 `data/snapshots`。既有 `store_test` 使用新產生的實例 ID，建置產物也可能隨工具鏈而異。比較重跑結果時可分別核對頂層 `M06-A05` 與 `M06-A06`。本次重跑兩區均相同。
