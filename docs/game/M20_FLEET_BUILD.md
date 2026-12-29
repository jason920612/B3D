# b3d-fleet 可攜版建置與原包驗收

使用者請看 ZIP 內的 [README](M20_FLEET_PORTABLE.md)。以下是維護者在 Windows x64 與 Linux x64 分別執行的驗收。這批產物為本機候選，未簽署或發行。

| 實測環境 | 檔案 | ZIP SHA-256 |
|---|---|---|
| [Windows x64 紀錄](M20_FLEET_PORTABLE_WINDOWS.json) | b3d-fleet-windows-x64.zip | `0056185457756194948c25af2a72992df44b5c456e8a7c370eeeb5697603f4f9` |
| [Ubuntu WSL2 x64 紀錄](M20_FLEET_PORTABLE_LINUX.json) | b3d-fleet-linux-x64.zip | `6fa0411eb6a399a6a6c1f23301d29fa6d017bff8533798c72040804ad8a7b8bc` |

每端從 ZIP 解壓至新的含空白路徑，核對逐檔摘要。工具的 PATH 指向空目錄，未傳入 Python 或 Blender 環境。Windows 保留系統處理器架構變數。驗收程式本身使用 Python 讀取 JSON 和唯讀資料庫。此方法核對工具執行時無需從 PATH 找到系統 Python 或 Blender，未涵蓋所有作業系統版本或全新安裝的實機。

兩端各執行 14 次 CLI，載入 Headland 原包專服。初次只派一組，32 項完成，33 項待續。續跑後 65 個世界都在 tick 3。再對 world-32 至 world-63 加 2 步，對 world-64 加 4 步。三個操作各重送一次，派送組數均為零，原生檢查點摘要未變且權威皆已停止。最後五頁各 13 項，逐世界核對三組 tick 分別為 3、5、7。原始碼層級的中斷、競爭與取消案例另見[多組驗收](M20_FLEET_TEST.md)。

## 重建

從專案根目錄使用已備妥的 [handover 建置環境](M20_HANDOVER_PORTABLE.md) 和 `scripts/requirements-m20-handover.txt`。兩端共用同份程式與建置目錄，先分別建置，再集中封裝。每次使用新的輸出路徑，既有產物不會被覆寫。Windows 使用虛擬環境 CPython 3.11，如建置工具另放於現成的目錄則加 `--tools` 指向該處。

```powershell
python -I -B scripts/build_m20_handover.py --fleet --output .runtime/m20/fleet-portable/final/windows
```

Linux 使用 Ubuntu x64 虛擬環境 CPython 3.14，需有 dpkg-query 和已安裝函式庫的授權檔。

```bash
python -I -B scripts/build_m20_handover.py --fleet --output .runtime/m20/fleet-portable/final/linux
```

兩端完成後在一端執行下列指令。封裝時會核對建置腳本、來源、鎖定版本與各檔案摘要。更換建置腳本後，舊報告仍可用於查核舊包，重新封裝須配合同版本的建置腳本。

```
python -B scripts/package_m20_handover.py --fleet .runtime/m20/fleet-portable/final .runtime/m20/fleet-portable/packages
```

在兩端各執行一次，將最後的 PLATFORM 替換為 windows 或 linux，原包路徑按實際位置調整。Linux 的暫存目錄必須可執行且支援私有權限。

```
python -I -B scripts/check_m20_fleet_portable.py .runtime/m20/fleet-portable/packages .runtime/m20/headland/packages/index.json 8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975 .runtime/m20/fleet-portable/PLATFORM.json
```
