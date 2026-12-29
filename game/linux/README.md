# Linux x64 原生核心

此目錄提供獨立 CMake 入口。共用上層世界模型、命令、快照與模組 ABI，使用 Linux 平台的檔案、程序、Unix socket 和動態載入實作。預設只建置無視窗核心，不需要顯示服務、Python 或 Blender。

從儲存庫根目錄執行以下命令。建置需 CMake 3.25 以上、Ninja、C++23 編譯器、OpenSSL 3 開發檔及支援 POSIX 執行緒的 glibc。平台層使用 Linux 的 `pidfd_open`、`close_range`、`memfd_create`、`/proc` 與 glibc 的 `posix_spawn_file_actions_addclosefrom_np`。

```bash
build="$HOME/.cache/b3d-development/linux20"
cmake -S game/linux -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=clang++
cmake --build "$build" --parallel 4
ctest --test-dir "$build" --output-on-failure
"$build/b3d-game" --registry
```

WSL 請在 Linux 家目錄或原生暫存目錄儲存執行資料。鎖檔要求當前使用者擁有且其他使用者無權存取。預設 Windows 磁碟掛載可能無法履行這項要求。可從 Windows 工作樹讀取來源，建置目錄仍用 Linux 檔案系統。

以下示範呼叫原生 CLI，輸出包含各世界的實例 ID。實例資料存放於這次建立的目錄。

```bash
root="$(mktemp -d)"
echo '{"protocol":"1.0","request_id":"create","operation":"game.runtime.create","targets":["甲","乙"],"parameters":{"fixture":"counter"}}' | "$build/b3d-game" --root "$root"
```

選用其他模組時另開建置目錄，設定 `-DB3D_MODULES=ON` 及 `-DB3D_MODULE_LIST=assets,physics` 等逗號分隔清單。模組可另有系統相依，詳見[模組接入](../EXTENDING.md)。共用的 Windows 渲染路徑不在本入口啟用。Linux 以 `.so` 載入經摘要核對的唯讀副本，與 Windows DLL 使用不同的呼叫慣例。測試不假定兩平台的模組摘要相同。

## Linux 島嶼玩家

開啟 `play` 需 SDL2 開發檔。啟用 Vulkan 另需 Vulkan 1.3 以上標頭與載入器、`glslangValidator` 及 `spirv-val`。Ubuntu 的對應開發套件為 `libsdl2-dev`、`libvulkan-dev`、`glslang-tools`、`spirv-tools`。如將開發套件解壓到私人目錄，可另傳 `-DB3D_SDL_PREFIX=/path/to/usr` 指定含有 `include`、`bin` 的目錄。

```bash
player="$HOME/.cache/b3d-development/play10"
cmake -S game/linux -B "$player" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=clang++ -DBUILD_TESTING=OFF -DB3D_MODULES=ON \
  -DB3D_MODULE_LIST=assets,npc,physics,play -DB3D_PLAYER_VULKAN=ON
cmake --build "$player" --target b3d-island b3d-game --parallel 1
"$player/b3d-island" --capabilities
run="$(mktemp -d)"
"$player/b3d-island" --backend vulkan --frames 3 --capture "$run/island.bmp"
```

移動執行檔時一併保留同層的 `shaders/vs.spv` 與 `shaders/ps.spv`。Vulkan 組態執行時需 `libvulkan.so.1` 和可用的驅動。驅動依 Vulkan 1.3 介面繪製場景，經讀回後由 SDL2 疊加 HUD、縮放及顯示。截圖為縮放前含 HUD 的 960×540 BMP，既有檔案不會被覆蓋。檢查輸出中的 `renderer.backend`、`renderer.device`、`renderer.fallbacks` 確認實際路徑。顯式要求 Vulkan 時失敗會回報錯誤。未啟用 Vulkan 的組態可改用 `--backend software`。

以 WASD 移動、滑鼠轉向、E 互動、空白鍵跳躍或煞車。Esc 開選單，W、S 選擇，Enter 確認，Q 返回。獨立遊戲 F5 存檔、F9 讀檔，錄製輸入時不允許中途讀檔。使用 `--headless --trace "$run/route.jsonl"` 產生通關軌跡後，可另以 `--backend vulkan --replay "$run/route.jsonl"` 檢查逐步摘要。無顯示器測試可設定 `SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy`，此結果只驗證模擬裝置下的流程。

## M11 編輯器宿主

用獨立目錄建置含 `lighting` 的宿主。這個組態另需 pkg-config 與 GdkPixbuf 2 的開發檔（Ubuntu 套件 `libgdk-pixbuf-2.0-dev`）。影像讀取支援已嵌入的 PNG、JPEG、BMP，輸出包含 PNG、半精度與單精度 HDR。Linux 的 M11 光照擷取使用 CPU，島嶼玩家仍能獨立選擇 Vulkan 或軟體繪製。

```bash
editor="$HOME/.cache/b3d-development/beacon20"
cmake -S game/linux -B "$editor" -G Ninja -DCMAKE_BUILD_TYPE=Release \
  -DCMAKE_CXX_COMPILER=clang++ -DBUILD_TESTING=ON -DB3D_MODULES=ON \
  -DB3D_MODULE_LIST=assets,lighting,npc,physics,play -DB3D_PLAYER_VULKAN=ON
cmake --build "$editor" --target b3d-game b3d-island assets_scene_test --parallel 2
ctest --test-dir "$editor" -R '^assets_scene_test$' --output-on-failure
python3 scripts/check_m11.py --exe "$editor/b3d-game" --output "$(mktemp -d)/capture"
```

原生 CLI 以 `game.material.compile` 產生材質候選。將候選摘要填入 `lighting.candidate`，以 `game.lighting.validate` 的 `bake=true` 烘焙視圖。後續 `game.render.capture` 指定 `shading=lit`、`backend=cpu_reference` 及 `lighting.bake_id`，再以 `game.render.inspect` 讀回指定像素的材質和光照分量。來源為 Blender 材質節點時，外部 Blender 的來源求值及烘焙另由編輯器橋接負責。原生光照驗收使用程式化材質，未包含外部 Blender。

## 已驗範圍

WSL2 Ubuntu 26.04 x86_64，核心 6.18.33.1、Clang 21.1.8、CMake 4.2.3、Ninja 1.13.2、OpenSSL 3.5.5。上列 Release 核心組態通過 15/15 項 CTest，包含檔案權限與鎖、模組切換、重播，以及 [linux_cli](tests/cli.cmake) 在含中文及空格的目錄中建立兩個世界，只推進第一個世界，從另一個 CLI 程序讀回 tick 3 和 0。`ldd` 顯示此組態未連結視窗、圖形和音效函式庫。

WSLg 的 X11 視窗使用 Mesa llvmpipe 26.0.8（Vulkan 1.4.335、CPU 裝置）執行 Vulkan 1.3 玩家路徑。短回放 60 tick，含守塔人對話和 HUD 的 BMP 可讀回，Khronos 驗證層未回報錯誤。完整回放與讀檔可用下列指令驗證，需另備 Python 3 執行驗收腳本。

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  python3 scripts/check_m10_gpu.py --binary "$player/b3d-island" --out "$run" --full
```

若修改路燈或光照著色器，請同時重建玩家及其 SPIR-V。下列檢查從編輯器範例載入路燈，以同一相機分別擷取關燈、120 cd 暖光和 320 cd 冷光。每種燈光有各自的關燈對照圖。驗證程式在地面取樣，比較 RGB 亮度差，也核對無視窗模式回報的燈位和照度。

```bash
SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
  python3 scripts/check_m10_lamp.py "$player/b3d-island" \
  --output "$run" --backends software vulkan
```

WSL2 的驗證範圍限 Linux 使用者空間與該虛擬化核心。獨立 Linux 實機、硬體 GPU、跨平台連線、完整安裝及封裝仍須按 [M20](../../docs/game/M20.md) 分別取證。Linux 工作程序以父程序死亡訊號和期限限制執行，尚未施加 Windows Job 等效的後代程序數量限制。
