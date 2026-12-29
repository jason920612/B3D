# Jetty 的 Windows 著色器編譯

Windows 編輯器由 `1d2f1b2` 建置。搬移整個 `editor/` 後，`.runtime/game/build/b3d-game.exe` 會依自身路徑尋找 `editor/python/python.exe`。只有編譯著色器時需要對應的 Vulkan SDK 與四項已核可的工具，詳見[工具摘要](../../game/render/shaders/build.py)。使用隨附 Python 不會免除編譯工具需求。

## 實測

[原始摘要](M20_JETTY_SHADER.json)記錄可攜版宿主、直譯器、編譯器及四個輸出。將編輯器複製到含中文和空格的私人目錄，在另一個工作目錄執行 `game.shader.build`，沿用 [M7 的相容候選](../../scripts/verify_m7_shader.py)將光強縮為一半。

1. 暫時改名副本的 `python/python.exe`。即使 `PATH` 仍有 Python，宿主也回覆 `CAPABILITY_UNAVAILABLE` 及 Win32 錯誤 2，沒有發布清單或切換版本。
2. 還原副本的直譯器，在新工作空間重送。D3D12 與 Vulkan 各產生頂點與像素著色器，DXC 和 SPIR-V 驗證均通過，四份檔案摘要與清單相符。候選未啟用，此項沒有比較 GPU 畫面。

## 重驗

從專案根目錄執行。先核對[編輯器來源與建置](M20_JETTY_BUILD.md)及產品摘要。用一個新的建置目錄產生非可攜版的編譯指令以供比較。若要精確重現，`$src` 應指向 `1d2f1b2` 的 `game/`。請先設定 `VULKAN_SDK` 並使用 Windows x64、Python 3.11 以上的開發環境。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$src = 'game'
$dev = '.runtime/jetty-shader-dev'
cmake -S $src -B $dev -G Ninja "-DCMAKE_CXX_COMPILER=$((Get-Command cl.exe).Source)" -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DB3D_PORTABLE_RELEASE=OFF -DB3D_MODULES=ON -DB3D_MODULE_LIST=all -DB3D_RENDER=ON -DB3D_ADVANCED_DXR=ON -DB3D_NPC_CLEARANCE=ON -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
if ($LASTEXITCODE) { throw 'Configure failed' }
python -I -B scripts/check_m20_jetty_shader.py --editor dist/B3D-Jetty-aa96688/windows-x64/editor --nonportable $dev --output "$dev/shader.json"
if ($LASTEXITCODE) { throw 'Shader check failed' }
```

[驗收程式](../../scripts/check_m20_jetty_shader.py)只執行信任的可攜版編輯器副本。非可攜版只核對 CMake 設定和產生的 `compile_commands.json`，要求只有 `render/shader.cpp` 帶有設定時選定的 Python 絕對路徑。既有輸出檔不會被覆寫。
