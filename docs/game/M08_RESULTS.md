# M8　實測紀錄

本頁區分固定輸入的資料驗證、真實 Blender 和原生執行結果。[快速開始](M08_START.md) 介紹操作。測試都建立新目錄，不覆寫原件。

| 編號 | 已取得的證據 | 邊界 |
|---|---|---|
| M08-A01 | [GUI 驗收](M08_GUI.md) 以 Blender 4.5.18 真實視窗將燈頭 x 從 0.125 m 改至 0.25 m 並改成綠色。兩個 CLI 將兩城建物倍率改為 1.35 和 1.65。重開核對永久 ID、藍牆與原件摘要，紀錄見 `demo/m8/gui/run-jxpwlctg/gui.json` | 同一輸入以獨立視窗和背景實例執行，固定相機離屏取樣。第 3 步只讓視窗實例換版，見下方四張畫面的比較 |
| M08-A02 | [同步驗收](M08_SYNC.md) 十項整合通過，核對三值衝突、過期解決、刪除、斷線再送、反向提案、真實 M10 第 2 步擷取與 Blender 4.5.17 重開 | 僅白名單位置可成為提案。擷取玩家後單獨提交，車輛、速度和執行中狀態保持不變 |
| M08-A03 | [交換驗收](M08_EXCHANGE.md) 七項通過，GLB、外置 glTF、USD 公分及公尺負縮放標尺的端點誤差在 0.1 mm 內。檢查 UV、法線、索引繞序、實例、材質、貼圖以及變體和缺件 | 以資料檢查正面方向，未以各外部播放器截圖交叉比對。USD 測試使用額外的 usd-core 25.11 |
| M08-A04 | 五項資產測試通過，含 M3 引擎與工具鎖。兩次乾淨編譯資料塊與清單一致。換貼圖時一份網格重用，重編零份。候選代理塊損壞、配額不足及取消均保留舊清單。原生載入器從只有執行檔和發布包的目錄讀回三個節點，破壞資料後回報 INTEGRITY_ERROR。另以規範化資料測試重建時重套生成物覆寫，缺少目標則回報衝突 | Windows 本機隔離目錄，未另建乾淨作業系統。跨兩個試玩實例的輸入測試另需 play 模組 |
| M08-A05 | [原生驗收](M08_BLEND.md) 兩個 Blender 建置並行，未授權拒絕烘焙，授權後道路面積均為 60 m²，永久 ID 和原件摘要不變，原版本可繼續編輯。另驗證外部貼圖打包 | 特定道路路線，未推廣到任意節點 |

## M08-A01　視窗與背景試玩

執行器採整合建置 `.runtime/game/build/b3d-game.exe`，玩家視窗採 `.runtime/m10/check/b3d-island.exe`，共同複製到獨立目錄。17 筆原生請求均成功。第 2、3 步核對玩家位置、視角、接地、駕駛、任務階段及燈塔狀態。每張畫面有 2,287 個像素映射到同一燈頭永久 ID。

| 取樣 | 視窗實例的線性 RGB | 背景實例的線性 RGB |
|---|---|---|
| 第 2 步 | 1、0.76025、0.25 | 1、0.76025、0.25 |
| 第 3 步 | 0.02499、0.94971、0.21997 | 1、0.76025、0.25 |

三張舊色影像摘要相同。畫面由 M7 從指定步及固定相機擷取，未以視窗桌面截圖比對。原始 `frames.json` 及 `requests.jsonl` 在 `demo/m8/gui/run-jxpwlctg/frames-104zjjoy/check-x82ovou3/`。

## 重現

從專案根目錄執行。靜態編譯器的完整紋理分級需 Pillow。USD 的額外套件安裝方式見交換驗收。各腳本會註明需要的建置和可略過的設備。此次本機紀錄在 `.runtime/m8`，其中 `asset-tests-e3e919c192e6463d97a7ff45985553dd` 收錄五項資產測試與版本摘要，`asset-tests-89c138931c8242a0b8991aba493c0ed1` 收錄交換測試，`sync-898461c7` 收錄同步請求與回覆。這些執行目錄不隨原始碼配送。

```powershell
./scripts/build_game.ps1 -BuildDir .runtime/m8/check -Headless -Modules assets -Target b3d-game
$env:B3D_TEST_BLENDER = '1'
$env:B3D_M8_GAME = "$PWD\.runtime\m8\check\b3d-game.exe"
python -m unittest discover -s tests -p test_m8_assets.py -v
python -m unittest discover -s tests -p test_m8_exchange.py -v
python -m unittest discover -s tests -p test_m8_blend.py -v
python -m unittest discover -s tests -p test_m8_sync.py -v
python scripts/check_m8_portable.py .runtime/game/build/b3d-game.exe
```

最後一項需包含資產和試玩模組，證據存入 `.runtime/m8/evidence/<執行識別碼>`。保留兩份原始 GLB、來源對應、發布清單、獨立執行檔、實例、`requests.jsonl` 和 `result.json`。原生程序的搜尋路徑只包含系統目錄。

M08-A04 的試玩輸入以 `.runtime/m10/check/b3d-game.exe` 和 `.runtime/game/build/b3d-game.exe` 分別實測，記錄在 `.runtime/m8/evidence/67235878258e4371b534351945b45955` 和 `.runtime/m8/evidence/73794ade2d2d4912a8c9beadd2de8aea`。兩個實例由相同 GLB 編譯包起步，送入相同的移動動作。第 2 步都使用原包，第 3 步只有訂閱更新的實例換包，第 6 步仍分別保持新舊版本。三次檢查兩者玩家位置均一致，停止時無來源變動。這一項只核對無視窗執行狀態。

## 其餘範圍

目前的細節層級是抽樣預覽。編譯器未自動修復快取、未做面級引用重綁，亦未完成 Blender 內建交換器與獨立交換器的整批效能比較。使用新版本的節點圖或拓撲需作完整來源匯入。CLI 的來源修改仍須依據當前版本，已編譯的舊包不受影響。
