# Jetty 獨立編輯器開發預覽

用[建置工具](../../scripts/m20_jetty.py)把編輯器、創作 CLI、原生宿主與試玩程式放在一個可搬移的 `editor/` 目錄。Jetty 啟用[可替換的 NPC 評分器](M14_SWAP.md)與[各視圖獨立換格](M12_REBASE.md)。獨立使用無須 Blender 或模型服務。開發預覽僅供本機使用，未變更 Inlet 的四產品發行包、索引或通道。

## 來源與工具

從目前專案根目錄執行，Git 必須已有所在平台的固定提交。只提供該提交的原始碼 ZIP 不含後續的建置工具與[額外 CLI 入口](M20_JETTY_CLI.md)。腳本從指定 Git 提交取出 524 份輸入，工作樹的本機修改不會混進編輯器。包括 `game/`、`b3d/`、封裝程式、燈塔建置器、對應的六份範例輸入與圖表測試來源。CMake 會比對內嵌小島與六份輸入。

以相對路徑為鍵、檔案 SHA-256 為值，將鍵排序後寫成不含空白與結尾換行的 JSON。這份清單的摘要只識別指定來源，未涵蓋 Python 安裝、外部編譯器或系統函式庫。

| 平台 | Git 提交 | 清單 SHA-256 |
|---|---|---|
| Windows x64 | `1d2f1b26214159e152ec9ca6b48e1175eb7cff01` | `f1ce7585ec81a9ac5e11c9542197562aa682d2e7d7659086078e4715565ab55d` |
| Linux x64 | `7d9f1571be5a994f01aa9f7ded612982955ecdb8` | `9805d1883ae9436d0be50ad27af31074f06b5b5f9dc8acb1bc0f167e08f57c56` |

兩份來源差在 `game/cmake/render.cmake` 與 `game/render/shader.cpp`。Windows 可攜版在編譯著色器時從編輯器旁的 `python/python.exe` 啟動，避免記住建置機的 Python 路徑。工具也檢查 Windows 編譯參數不含 `B3D_SHADER_PYTHON`。Linux 此次沒有使用這兩份檔案。

兩端都需要 Git、CMake 3.25 以上、Ninja、Python 3.11 以上和 C++23 工具鏈。執行 `build` 時指定尚不存在的短路徑。工具在裡面依序建立 `source/`、`build/` 和 `editor/`。預檢可單獨執行 `configure`，會建立來源與 CMake 組態，請為後續完整建置另選新目錄。已存在的目的地會被拒絕。

## Windows x64

用 PowerShell、Visual Studio 2022 C++ x64 工具、Windows SDK、[受支援的 Vulkan SDK](M20_BOOTSTRAP.md) 與含 Tcl/Tk 的乾淨 CPython。封裝會複製這個 Python 的直譯器與標準函式庫。設定好 `VULKAN_SDK` 後在同一個終端執行。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$root = '.runtime/jetty-w'
python -I -B scripts/m20_jetty.py build --output $root --jobs 4
if ($LASTEXITCODE) { throw 'Jetty build failed' }
& "$root/editor/b3d-editor.exe" schema game.editor.open --json
```

建置使用 `Release`、`B3D_PORTABLE_RELEASE=ON`、全部 13 個模組、`B3D_RENDER=ON` 與 `B3D_ADVANCED_DXR=ON`。編入 DXR 路徑不代表每台機器都能執行。

## Linux x64

在 Linux 原生檔案系統的私人目錄建置。需要 Clang、OpenSSL 3、pkg-config、GdkPixbuf、SDL2、Vulkan 1.3、glslang 與 SPIR-V Tools，包含開發標頭與函式庫。若工具安裝在私人前綴，將下方 `/usr` 換成對應的路徑。Linux 啟動器從 `PATH` 取得系統 `python3`。要開圖形介面需該直譯器具備 Tk 和可用的顯示環境。

```bash
set -e
umask 077
root="$HOME/b3d-jetty-l"
python3 -I -B -c 'import tkinter'
python3 -I -B scripts/m20_jetty.py build --output "$root" --jobs 4 --sdl-prefix /usr
"$root/editor/b3d-editor" schema game.editor.open --json
```

Linux 版使用 `Release`、11 個模組以及試玩程式的 Vulkan 路徑。編輯器使用系統 Python 啟動，未編入 Windows 的 `editor`、`release` 兩個原生模組。兩平台皆以 `B3D_NPC_CLEARANCE=ON` 編譯。外部評分器會綁定所在平台和靜態庫摘要。既有實例的回復點應搭配原宿主保存。

## 核對與另建 CLI 入口

在原建置機執行下列核對。它只讀取檔案，不重編或啟動編輯器。Linux 把 `python` 換成 `python3`。成功時標準輸出為 `success=true` 的 JSON。檢查涵蓋來源、CMake 必要選項與模組、評分器版本與函式庫鎖、宿主、試玩程式、啟動器、創作程式及三個模型。搬移時需完整保留 `editor/.runtime/`，Linux 還須保留執行權限。

```powershell
python -I -B scripts/m20_jetty.py verify --source "$root/source" --build "$root/build" --editor "$root/editor"
```

另需在產品旁使用短指令時，可用同一個 `$root` 執行 [CLI 入口建置器](M20_JETTY_CLI.md)。Windows 執行 `python -I -B scripts/jetty_cli/build.py "$root"`，Linux 執行 `python3 -I -B scripts/jetty_cli/build.py "$root"`。此步獨立於編輯器封裝。

## 本輪驗證範圍

Windows MSVC 19.44 與同機 WSL2 Clang 21.1.8 各在新目錄通過腳本的 `configure` 與來源檢查。Windows 重用已存在的輸出目錄被拒。兩平台的實際編譯由各自的建置流程執行，未再用此腳本做第二輪完整重建。

兩端最初取自 `aa96688`，後續套用 `7d9f157` 唯一不同的 `game/advanced/snapshot.hpp` 再編譯，以支援 Linux CPU 光照讀取世界快照。Windows 另重建至上表的 `1d2f1b2`。工作目錄名稱中的 `aa96688` 僅指最初來源。核對 524 份共用輸入時，Windows 暫存目錄額外的 `scripts/build_m6.ps1`、`scripts/build_game.ps1`、`scripts/m20_causeway_worlds.py` 和 Linux 暫存目錄額外的 `examples/city/protocol.json` 不計入上述摘要。

兩端的原封編輯器均通過 `verify`。[雙平台紀錄](M20_JETTY_BUILD.json)列出最終來源、模組、各執行檔與靜態評分器摘要。這項檢查僅核對上述檔案，未評定所有操作、實體 GPU 或獨立主機資格。
