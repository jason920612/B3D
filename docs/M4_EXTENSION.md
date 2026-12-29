# M4 · 編譯原生道路擴充

建置設定 `extension` 會把 [road.cpp](../examples/engine/extension/road.cpp) 編譯成 Windows x64 DLL，連同 [Blender 啟動模組](../examples/engine/extension/b3d_road.py) 安裝至新建的 Blender 副本。副本裡的 Blender 主執行檔與原版位元組相同。這條流程適合迭代獨立幾何演算法。若要重新編譯 Blender 本體，使用 [release 建置](M4_BUILD.md)。

## 從命令列建置

使用已安裝的 Visual Studio C++ x64 工具、Windows SDK 與含 Python 的可攜 Blender。每個候選需預留至少一份執行環境的磁碟容量。以下 PowerShell 範例從專案根目錄執行，選用尚未使用的工作空間及分支名稱。

```powershell
$ws = '.\road-lab'
.\b3d.cmd workspace init road-lab --path $ws --json
.\b3d.cmd engine fork --from official --name road-dev --path .\examples\engine\extension --workspace $ws --json
.\b3d.cmd engine build road-dev --profile extension --preflight --workspace $ws --json
.\b3d.cmd engine build road-dev --profile extension --workspace $ws --json
```

建置成功後從結果取得候選 `build_id`，在同一個工作空間執行 `engine test <build_id> --suite city-node`。測試成功才可啟用。修訂方式見 [來源工作樹](M4_SOURCE.md)。原始碼及 DLL 在本機帳戶權限下執行，僅使用信任的輸入。編譯程序使用獨立目錄及明列的環境變數，不提供作業系統級沙箱。

## 變更前後可驗證的差異

候選 Blender 在啟動時註冊網格操作器 `bpy.ops.mesh.b3d_road`。它呼叫同目錄 DLL 的 `b3d_road_v1`，以原生程式產生頂點及面。輸出的物件保留生成參數與增益，為可編輯的普通網格。它不需要場景載入時執行程式，亦不會自動重新生成。

| 參數 | 預設 | 用途 |
|---|---:|---|
| width | 6 | 每列左右頂點在 X 軸方向的間距，單位公尺 |
| length | 10 | Y 軸方向長度，單位公尺 |
| segments | 4 | 四邊形數目，合法整數範圍 1 至 65,536 |
| bend | 0 | 中心線的橫向振幅參數，單位公尺 |

中心線的位移為 `bend × bend_gain × sin(2π y / length)`。預設輸出 10 個頂點、4 個面，總面積 60 平方公尺。當 `bend=2`，第 2 列左端點的 Y 為 2.5。把 `constexpr double bend_gain = 0.5;` 調成 `1.0` 並重建後，該點 X 應從 −2 變成 −1。道路非零彎曲時的寬度仍按 X 軸計算。

## 失敗與驗收

每次建置目錄內的 `extension.log` 包含編譯命令與診斷。編譯失敗不部署執行副本。失敗後使用修正過的來源重新提交，舊版和舊日誌保留。`runtime` 內的 `b3d_road.dll` 與版本目錄 `scripts/startup/b3d_road.py` 一併參與候選識別。

執行 `$env:B3D_TEST_EXTENSION='1'` 後，以 `python -m unittest tests.test_forge_extension -v` 驗證來源及輸出邊界、故意編譯失敗、修改演算法後重建、以獨立 Blender 保存與重開道路並量測。測試另需約 1 GB 暫存磁碟空間。
