# M20 可攜式更新工具建置

`b3d-update` 是獨立的選用 CLI。Windows 與 Linux 原有的玩家、編輯器、專服和 SDK 八包均不需要此工具即可離線使用。工具不含測試倉庫、信任根、簽章金鑰、原生安裝器或發佈功能。

## 使用本機產物

兩平台建置完成後，在工作樹執行下列命令封裝到新的目錄。封裝器核對來源及逐檔摘要，寫入後再讀回每個檔案，比對大小、權限及 SHA-256。已存在的輸出目錄會被拒絕。

```powershell
python -B scripts/package_m20_updater.py .runtime/m20/updater-build/final dist/B3D-M20-updater-17b4d51a
```

交付時一併保留 `manifest.json` 與 `SHA256SUMS`。使用者只需完整解開對應平台的壓縮檔，詳見[操作指南](M20_UPDATE.md)。

複製整個 `dist/b3d-update/`，保留 `_internal/` 與 `licenses/`。執行端不必另裝 Python。可先查看所在平台、產品、批次目標和參數。

```powershell
$tool = '.runtime/m20/updater-build/final/windows/dist/b3d-update/b3d-update.exe'
& $tool capabilities
& $tool update --help
```

```bash
tool=.runtime/m20/updater-build/final/linux/dist/b3d-update/b3d-update
"$tool" capabilities
"$tool" update --help
```

實際更新需由操作者另行提供可信根、根摘要、正式安裝器及其摘要、預期的目前版本和目標版本。每個安裝根各傳一個 `--target`。Linux 快取須使用本人持有、其他帳號不可寫入的本機目錄。請勿從未驗證的下載位置同時採信程式和摘要。

## 重新建置

以下命令在專案根目錄執行，各自選擇新的輸出目錄。Windows 使用 CPython 3.11 x64。Linux 使用 CPython 3.14 x64、venv、Python 動態庫、binutils 及 Debian 套件授權目錄。初次建置需能從 PyPI 取得雜湊鎖定的 wheel。

```powershell
python -I scripts/build_m20_updater.py --output .runtime/m20/updater-build/rebuild/windows
wsl -d Ubuntu -- python3 -I scripts/build_m20_updater.py --output .runtime/m20/updater-build/rebuild/linux
```

[建置腳本](../../scripts/build_m20_updater.py)在新暫存目錄建立 venv，依[專用鎖檔](../../scripts/requirements-m20-updater.txt)安裝相依套件並執行 `pip check`。PyInstaller 6.22.3 使用目錄模式，僅從專案複製 `b3d/__init__.py` 和 `m20_update`、`m20_trust`、`m20_transfer`、`m20_stage`、`m20_archive` 五個模組。建置後檢查封裝模組、檔案類型、連結、複製前後的 SHA-256，並從專案以外的目錄執行 `capabilities`。不修改系統 Python。

## 本機證據

本次產物位於 `.runtime/m20/updater-build/final/`。各平台的 `build.log` 保留命令和模組清單，`report.json` 記錄原始碼、鎖檔、建置器和產物逐檔摘要。單獨驗證啟動程式無法涵蓋動態庫，請一併核對報告中的 `files`。

| 平台 | 檔案數 | 啟動程式 SHA-256 | report.json SHA-256 |
|---|---:|---|---|
| Windows x64，Python 3.11.9 | 124 | `cfc939c05d20bb7a1f0e1ed73a9337d6f7db326485ac01d4ba53ab8652bc8064` | `e61d346a3bd39d3129b6ec5e49cb85b40b83773465fd67ae2193dff1f3e9cd2c` |
| WSL2 Ubuntu x64，Python 3.14.4 | 103 | `9569524894d8a12feb14f665f7963d788cebd27d10d791aeb5652a91e88fb674` | `7e68db6e3424f013189054ea051955e0792c2fbc614c6a35fb4c96d3eaae0e32` |

兩端均確認 `importlib.metadata` 可讀取產物中的 tuf 7.0.1、securesystemslib 1.6.0、cryptography 51.0.1、urllib3 2.8.1、cffi 2.1.1 及 pycparser 3.12。兩端啟動結果均回報 `repository-client`、四種產品、可指定多目標及 `publication=false`。完整倉庫驗收另由[更新檢查](../../scripts/check_m20_update.py)執行。

`licenses/` 保留 CPython、Python 套件、PyInstaller 和可定位的 Linux 動態庫授權文件。Windows 原生執行庫、其餘第三方元件及專案散布條件仍待發行審核。兩個環境共用同一部開發機，尚未確認乾淨機器、舊版 glibc 相容性、跨次建置逐位元重現或公開發行資格。
