# 在 Blender 本體加入原生道路節點

這個範例從 Blender 4.5.18 的 C++ 來源建立候選版，向 Geometry Nodes 登記 `GeometryNodeB3DRoad`。每條車道對應一個四邊面，可調整車道數、單車道寬度及長度。要繼續編輯節點，請用含此節點的候選執行檔開啟 `road.blend`。官方版不認識新增節點，請保留原件。

## 用專用候選版直接開啟作品

在檔案總管雙擊驗收目錄的 `open-road.cmd`，或從 B3D 根目錄在 PowerShell 執行下面的命令。啟動器使用同一目錄內的特定建置和作品，不用變更檔案關聯或目前通道。每次開啟會在 `sessions` 下建立獨立暫存和設定目錄。建議另存自己的修改。

```powershell
.\demo\m4\core\open-road.cmd
```

## 準備工作

在 Windows PowerShell 切換到 B3D 根目錄。先依[建置說明](M4_BUILD.md)準備 Blender 4.5.18 來源、對應 Windows x64 程式庫、Visual Studio C++ 工具組、CMake、Ninja、Git 與 Python。來源置於 `.runtime/m4/src`，本機快取位置在 `.runtime/m4/config.json`。編譯器會執行建置腳本，僅在受信任的原始碼樹操作。

此處的 `release` 是編譯 Blender 本體的設定名稱。本機驗收配置使用 Blender Lite、啟用內嵌 Python，並採用降低最佳化程度的 MSVC 選項，沒有編入 Cycles。跨通道的動畫測試由原始官方版執行。不可用兩版的執行時間推論正式效能差異。

## 執行一次完整驗收

```powershell
python scripts/m4_core.py --jobs 12
```

第一次執行使用 `demo/m4/core`，之後另建子目錄，確切位置印在第一行。若同一份編譯快取正在建立基準，可分兩階段執行。將示範中的目錄換成該次第一行印出的位置，並等候基準程序成功退出，再接續第二行。

```powershell
python scripts/m4_core.py --prepare-only
python scripts/m4_core.py --resume .\demo\m4\core --jobs 12
```

腳本每次以獨立的 CLI 用戶端請求服務。非同步建置工作識別、補丁來源摘要、每個步驟的結果、測試報告及編譯日誌位置記入該次的 `report.json`。可另開終端機查詢。

```powershell
$ws = '.\demo\m4\core\ws'
.\b3d.cmd engine jobs --workspace $ws --json
.\b3d.cmd engine list --workspace $ws --json
.\b3d.cmd engine history --workspace $ws --channel stable --json
```

## 通過條件

1. 獨立建立 `lane` 分支，套用[含錯補丁](../examples/engine/core/broken.patch)。建置須因 `B3D_INTENTIONAL_COMPILE_ERROR` 失敗。相依庫缺件、磁碟不足或其他錯誤都不算通過。確認原穩定版仍可使用。
2. 以含錯來源摘要套用[修正補丁](../examples/engine/core/fix.patch)，檢查與官方版本的差異，從同一份快取重建獨立執行檔。若只需查看或移植完成版，另有[直接套用在原始版本的補丁](../examples/engine/core/road.patch)。
3. 在專用示範工作空間先嘗試啟用未測試的候選，應被拒絕。執行 `engine test` 的 `city-node` 套件，要求獨立程序建立並重新開啟節點。三條車道、每條 3.5 公尺、長 24 公尺時，面積為 252 平方公尺。改成四條後面積應為 336 平方公尺。
4. 兩個版本讀取同一份原版立方體場景，幾何指標應一致，只有候選有新增的道路節點。原版開始輸出動畫後，啟用候選、建立新場景並回退。確認舊任務全程維持原引擎，新場景鎖在候選版，回退後新建的場景使用官方版。
5. 只有全部通過後才寫入 `report.json` 的 `passed: true`。新節點檔在同目錄的 `road.blend`。執行檔位置可由報告 `steps.fixed-build.path` 取得。淨版、含錯版及修正版均有各自的不可變來源快照。

未完成的示範可用 `--resume` 續接已登記的工作。若中斷時通道已切至候選，先查詢通道歷史並確認沒有其他人變更，再使用 `engine rollback --channel stable --to official --expected 候選識別` 回退。此操作不會改寫已保存的場景。

## 本機驗收紀錄

本次執行目錄為 `demo/m4/core`。原始碼含 13,712 個檔案。錯誤版在 `node_geo_mesh_primitive_grid.cc` 第 88 行得到 MSVC C1189，修正並增量連結後，在重新開啟的原生節點中讀得 8 個頂點、3 個四邊面、面積 252 平方公尺。改成四車道後為 10 個頂點、4 個四邊面、面積 336 平方公尺。原版輸出的 48 幀動畫跨越通道切換和回退。回退後，CLI 對鎖定候選的場景執行 `geometry road`，確認仍能建立三車道模型。

詳見 `report.json` 的 `steps.broken-build`、`steps.fixed-build`、`steps.test`、`steps.compare`、`steps.history` 及 `cli_road`。同目錄的 `preflight.json` 是基準編譯仍在進行時的預檢，當時共用快取由基準編譯程序持有；最終驗收以 `report.json` 為準。雙擊啟動器已核對檔案位置，未自動開啟 GUI。
