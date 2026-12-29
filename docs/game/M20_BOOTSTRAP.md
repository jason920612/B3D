# 從全新檢出建立 M20 本機預覽

從倉庫根目錄執行 [m20_bootstrap.py](../../scripts/m20_bootstrap.py)。同一套入口可以各自在 Windows x64 和 Linux x64 編譯玩家、專服、SDK、編輯器。每個產品另附正式模式的本機安裝器。腳本不下載工具，不需要 Blender 或舊候選，也不切換任何通道。

選用自己信任的來源與工具鏈。Windows 編輯器會從啟動腳本的 CPython 基底目錄複製直譯器、標準函式庫和 Tcl/Tk。請使用乾淨的原廠安裝，避免把自訂內容放入本機預覽。Linux 編輯器則採用啟動環境的 `python3`。本流程與[前版升級](M20_FOUNDRY_BUILD.md)分開，不驗證舊存檔跨版本相容性。

## Windows x64

準備 Visual Studio 2022 C++ x64 工具、Windows SDK、CMake 3.25 以上、Ninja、完整的 CPython 3.11 以上和 Vulkan SDK。本版 Windows 編輯器的授權清冊需有 `tcl/tk8.6/license.terms`。先確認 `VULKAN_SDK` 指向包含 `Bin` 的 SDK 根目錄。專案在[著色器建置器](../../game/render/shaders/build.py)固定四個工具摘要，工具不合時預檢即停止。選用較短的可寫來源路徑，留給 CMake 和編輯器的巢狀檔案。

在同一個 PowerShell 視窗內依序執行。第一步只為當前程序設定工具鏈。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
python -B scripts/m20_bootstrap.py check
if ($LASTEXITCODE) { throw 'tool check failed' }
python -B scripts/m20_bootstrap.py build --name w --jobs 2
if ($LASTEXITCODE) { throw 'build failed' }
$root = '.runtime/m20/bootstrapw-build'
Get-ChildItem "$root/release/packages"
& "$root/release/離線 測試/windows-x64/player/b3d-player.exe" --headless --dock --dock-measure
```

若要實際操作，開啟上述玩家執行檔，或傳入 `--dock --dock-view split`。從 `release/packages/` 取出玩家 ZIP 時要完整解壓，同目錄的多人客戶端和著色器是玩家的一部分。

## Linux x64

使用原生 Linux 檔案系統的私人目錄。需要 Clang C++23、CMake 3.25 以上、Ninja、pkg-config、readelf、OpenSSL 3、GdkPixbuf、SDL2、Vulkan，及相應的開發檔。另需 `glslangValidator` 或 `glslang`、`spirv-val`、含 Tk 和 tar 解壓過濾器的 Python 3.11 以上。請確保 `python3 -I -B -c 'import tkinter'` 也可成功，編輯器啟動時使用隔離模式。若本機以其他前綴安裝 SDL2、Vulkan 和著色器工具，將下列兩個 `/usr` 改成實際前綴。

```bash
set -e
umask 077
python3 -B scripts/m20_bootstrap.py check --sdl-prefix /usr
python3 -B scripts/m20_bootstrap.py build --name l --jobs 2 --sdl-prefix /usr
root=.runtime/m20/bootstrapl-build
ls "$root/release/packages"
"$root/release/離線 測試/linux-x64/player/b3d-player" --headless --dock --dock-measure
```

`check` 不會寫入建置目錄。它檢查基礎工具與部分平台相依項，標頭、連結能力和驅動仍分別由 CMake、編譯與執行階段驗證。請勿以 `-O` 或 `PYTHONOPTIMIZE` 略過驗收斷言。

## 判讀成果

`--name` 為 1 至 32 個英文字母或數字，分別對應 `.runtime/m20/bootstrap<name>-build/`。同名工作會被拒絕，失敗資料保留供診斷，重試換用新名稱。`--jobs` 設定原生主要建置的平行數，範圍 1 至 8。

| 路徑 | 可核對的結果 |
|---|---|
| `tools.json`、`snapshot.json` | 工具位置與版本、當次原生及編輯器來源摘要 |
| `logs/`、`<platform>-network.json` | CMake 與建置日誌、實際專服與客戶端交握 |
| `stage/` | 同平台四包的來源輸入，含必要的編輯器執行環境 |
| `release/packages/index.json` | 四包的版本、摘要和相容性 |
| `release/evidence/<platform>-x64/probe.json` | 原封解壓後玩家重播、存讀接續、編輯器範例讀回及工具探測 |
| `release/sdk/report.json` | 使用原封 SDK 建立範例、拒絕錯誤 ABI，並保留正常模組 |
| `ready.json` | 以上程序成功且來源、暫存輸入均未漂移後才寫入，包含逐檔摘要 |

請勿僅依壓縮檔存在判斷建置成功。這些檢查不包含真機視窗、乾淨電腦或正式簽署。工具位置和原始日誌可能含本機路徑，請留在開發機。

## 合併雙平台八包

兩端應使用同一份原始碼。將每側的 `ready.json`、`snapshot.json` 和完整的 `stage/` 放在各自的目錄中，請保留 `stage/editor-dist/.runtime/` 等隱藏項目。只接受自行核可的兩份本機資料。摘要能核對搬移前後的內容一致性，無法單獨證明來源可信。

```powershell
python -B scripts/m20_bootstrap.py combine --name pair --windows .runtime/m20/bootstrapw-build --linux .runtime/m20/bootstrapl-build
```

`combine` 先按檔名與 SHA-256 核對當前檢出和兩份建置來源，再比對暫存目錄。封裝由 [M20 候選工具](../../scripts/m20_candidate.py)檢查兩端交握及存檔格式。一致時建立 `.runtime/m20/bootstrappair-combined/packages/`，同一個新索引包含八份產品。合併改變了發行身分，原本的單平台試驗只證明合併前的版本。另在兩平台以 `scripts/m20_probe.py` 及 [SDK 驗收](M20_SDK_TEST.md)複驗新索引後，再依[交付要求](M20.md)評估。

## 兩平台從零建置實測

[本機摘要](M20_BOOTSTRAP.json)使用 [ffc46f1](https://github.com/jason920612/B3D/commit/ffc46f199ea65c8b55907d133e7d9a7bad23fbb6) 的兩份 Git 封存，另附本次的建置與稽核腳本。兩端都是新解出的來源目錄，開始前均無 `.runtime`，沒有採用任何先前的產品包。Windows 與 WSL2 Ubuntu 共用同一台開發機，工具鏈已安裝。Windows 使用 CPython 3.11.9、Tk 8.6、CMake 4.3.3 和 Vulkan SDK 1.4.363.0。Ubuntu 使用私有家目錄、CPython 3.11.15、Tk 9 和 CMake 4.2.3。兩端的主要建置均採 `--jobs 2`。

兩份來源清單均有 494 項，檔名及摘要逐項相同。Windows 和 POSIX 對路徑大小寫的排序不同，故 `snapshot.json` 原始檔的摘要不同。`sorted_source_sha256` 是將同一份對照表依鍵排序並以 Python `json.dumps(source, sort_keys=True)` 輸出後的共同摘要。合併前另以隔離副本模擬來源清單少一檔和暫存目錄多一檔，兩次皆在封裝前拒絕。

| 候選 | 實測 |
|---|---|
| Windows `d5b84d79` | 原生重編、兩世界交握、四包完整性、玩家重播與中斷續跑、編輯器範例、SDK 正常與不相容模組 |
| Linux `8859429b` | 同項目在 Ubuntu 原生檔案系統驗證 |
| 合併 `80311a72` | 八包產品內容與各自單平台版本一致。另在兩端重新跑過合併索引的產品檢查及 SDK 範例 |

上方兩條碼頭命令都在第 5,602 步完成，終態摘要同為 `4366004e7d9cce28f71592e46f8702d16538dda76f0c626aeeae85d6ed72722d`。合併後會重產清冊及建置來源紀錄，不能要求所有壓縮檔的雜湊沿用。這批結果只適用於記錄的來源、工具與本機執行環境。

Windows 首輪遇到封裝及編輯器工作空間的深層雜湊目錄超出傳統路徑長度，延伸路徑又不相容於 SQLite 的檔案 URI。修正後以同一批已編譯輸入重新封裝，並於短的私人暫存目錄執行驗收，未變更系統設定。若本機預設暫存路徑很長，請在當前程序選用較短、僅自己可寫且允許執行程式的暫存目錄。原生編譯和最終解壓也宜使用短路徑。

### 重新核對報告

[摘要工具](../../scripts/m20_bootstrap_report.py)需要比合併更多的原始證據。兩端各自保留 `ready.json`、`snapshot.json`、`tools.json`、`<platform>-support.json`、`<platform>-network.json`、`<platform>/compiled.json`、`<platform>-server/compiled.json`、`release/packages/`、`release/evidence/<platform>-x64/probe.json` 及 `release/sdk/report.json`。`<platform>` 填入 `windows` 或 `linux`。另將合併版的兩份驗收輸出分別放在 `recheck/windows-x64/` 和 `recheck/linux-x64/`，各含 `probe.json` 與 SDK 的 `report.json`。沒有另行重驗合併版時可省略 `--recheck`，此時結果不含 `rechecked`。

```powershell
python -B scripts/m20_bootstrap_report.py --windows .runtime/m20/bootstrapw-build --linux .runtime/m20/bootstrapl-build --combined .runtime/m20/bootstrappair-combined --recheck .runtime/m20/recheck --output .runtime/m20/new-report.json
```
