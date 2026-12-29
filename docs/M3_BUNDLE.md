# 攜出與接手 M3 工作空間

在 Windows PowerShell 指定來源，以及兩個尚未存在的目錄。工作空間、封裝及還原副本可位於不同磁碟。

```powershell
$ws = '.\my-studio'
$copy = '.\studio-copy'
.\b3d.cmd workspace export --workspace $ws --path .\studio-package --json
.\b3d.cmd workspace import --workspace $copy --path .\studio-package --json
.\b3d.cmd scene list --workspace $copy --json
.\b3d.cmd tool search --workspace $copy --json
.\b3d.cmd sim list --workspace $copy --json
```

若已有同名目錄，請為封裝及副本各選一個新位置。匯出與匯入保持原有分支版本，回覆列出場景名稱，以及工具套件、工具執行及模擬紀錄的數量。搬移後用 `scene inspect` 讀取新位置的原生檔與輸出檔，舊終端保存的絕對路徑仍指向原工作空間。

## 保存範圍

- 有 M3 資料表時使用 `b3d-workspace/2`，仍接受 M1、M2 的第 1 版封裝。共同的城市、版本與共享材質規則見 [M2 共享資產](M2_ASSETS.md)。
- 一般場景保留每個已發布版本的 `scene.blend`，以及該版本步驟結果 `path`、`files` 明列的 `studio://` 產物。序列包含逐幀影像，OBJ 包含匯出器產生的旁檔。不掃描額外私人檔案、臨時目錄或未發布候選。
- 只有唯讀步驟的單次拍攝與匯出不建立版本，這些輸出不隨工作空間搬移。若要一起封裝，請將輸出步驟加入建模或其他修改場景的同一次 `scene.create` 或 `scene.run`，也可以另外保管唯讀輸出。
- 登錄工具攜帶宣告式定義、版本、已啟用的依賴鎖及重播參數。匯入時依本機規則重新驗證工具與權限。外部工作流檔、未登錄工具、執行權杖、系統偏好、Blender 執行檔及工作階段不在封裝內。
- 模擬保存輸入、求解器識別、檢查點、軌跡與來源紀錄。執行新模擬或繼續編輯仍需目標機器的相容程式。

## 驗證與失敗處理

在新目錄暫存並核對資料摘要、已發布場景與操作輸出清單。M3 場景缺檔或摘要不符、啟用鎖不一致、模擬紀錄損壞時拒絕還原，保留來源與封裝。請從完整來源重新攜出。封裝只應取自可信來源，摘要用於偵測檔案差異，不證明作者身分。

執行 `$env:B3D_TEST_BLENDER='1'` 之後，在專案根目錄執行 `python -m unittest tests.test_bundle tests.test_bundle_m3`。實機測試使用獨立臨時工作空間建立方塊並輸出 OBJ，搬移後將原目錄改名，驗證輸出的內容，再由 Blender 重開副本新增第二個方塊。
