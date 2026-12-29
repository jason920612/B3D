# M5 · 兩種發行包的 Blender 視窗驗收

## 操作方式

精簡包需要指定外接 Blender。完整版可直接使用安裝目錄中的 Blender。在含 `b3d.exe` 的目錄開啟 PowerShell，若目前終端設過 `B3D_BLENDER`，該值優先於內建引擎。先用 `engine list` 確認所選路徑符合預期。

已有 M1 城市場景的使用者可直接啟動協作。以下以 `city_main` 為例。

```powershell
$ws = 'D:\MyProject'
.\b3d.exe engine list --workspace $ws --json
.\b3d.exe collab open --workspace $ws --scene city_main --actor designer --json
```

在另一個終端依照 [M2 共同創作](M2_COLLAB.md) 的操作，讀取目前版本再修改房屋高度，並檢查視窗中的變化。另存含協作修改的原生檔可以使用 `collab export`。M3 一般場景可在 GUI 查看交付檔，尚未支援城市專用的即時欄位同步。

背景工作不能使用 `screen.screenshot` 或 `view3d.view_camera` 這些需要視窗的操作。可用 `api describe --identifier screen.screenshot` 查詢限制。嘗試用背景 `api call` 執行時回傳 `CAPABILITY_UNAVAILABLE`，其中 `details.requires` 為 `gui`，`details.alternative` 提供可用的場景預覽途徑。這類失敗不會建立新場景版本。

## 開發者重現 A02、ENG-01、ENG-02

需要已登入的 Windows 桌面、測試驅動程式使用的 Python 3.11、兩份含 `manifest.json` 的發行包解壓目錄，以及與完整版相同建置的外接 Blender。請在開發專案根目錄執行。將範例路徑換成實際位置。

```powershell
python scripts/accept_gui.py --core 'D:\B3D Core' --full 'D:\B3D Full' --external 'D:\Blender\blender.exe' --out demo/m5/gui/verified
```

兩包各自檢查發行清單的檔案大小與 SHA-256。測試程式將工作目錄移到臨時中文路徑，移除產品子程序的 Python 路徑與開發環境變數。命令列以指定產品的 `b3d.exe` 執行，不需要使用系統安裝的 Python。GUI 用該產品內嵌的 Python 呼叫與 `collab open` 相同的啟動函式，附加僅供驗收的只讀資料探針和截圖程序。

精簡包先建立含兩棟樓及一個普通立方體場景的共用封裝。兩種發行包分別匯入獨立副本，檢查原立方體 ID 與 2 公尺尺寸，然後增加另一個立方體，再讀回原物件。對無視窗模式提出截圖要求時應取得缺件說明且版本不變。

城市驗收使用獨立 Windows 桌面、獨立偏好設定和暫存目錄，以真正的 Blender 視窗載入原生檔。從 CLI 把第二棟房屋高度調為原本的 1.35 倍，從視窗中的 Blender 物件直接讀取尺寸並擷取畫面，隨後另存，再由另一個無視窗 Blender 程序重開核對。測試不操作使用者的視窗，也不模擬人工滑鼠拖曳。

結果資料夾含 `report.json`、`core-gui.png`、`full-gui.png`、`core.blend` 及 `full.blend`。重跑時如目的目錄存在，會另建 `run-*` 子目錄。此次測試證明同機、同引擎建置、不同執行路徑的可攜性，跨引擎變更請另查 [遷移指南](M5_MIGRATION.md)。
