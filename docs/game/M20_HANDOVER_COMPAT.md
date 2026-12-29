# M20 專服診斷版交接

本機試驗驗證一項具體升級。管理者使用既有[可攜控制器](M20_HANDOVER_PORTABLE.md)，在保留遊戲進度的情況下更換專服執行檔，再將新進度接回原版。兩端共用同一部開發機。這個候選只含 Windows 與 Linux 專服，不會改變原有八包或公開通道。

## 驗收結果

兩平台均通過 `17b4d51a → 125641f8 → 17b4d51a`。每端執行 16 道解壓版控制器命令、7 道原玩家包的原生客戶端命令，以及 4 道診斷命令。兩個世界一起切換。每次切換前排空管理入口，拒絕新加入，切換後以原生客戶端重連。見[兩平台完整摘要](M20_HANDOVER_COMPAT.json)。

| 階段 | 實測結果 |
|---|---|
| 原版切至診斷版 | 第二筆互動仍在排隊時開始切換，舊版停服前完成裁決。新服務進度為 2、0，舊連線失效。重新加入後已裁決序號為 2。 |
| 診斷版 | 確認原檢查點已停服，再從活動檢查點查到一條連線與一筆排隊輸入。將測試副本的 tick 改動後，診斷工具回傳錯誤碼 5。四次讀取前後檢查點位元組都沒有改變。 |
| 診斷版切回原版 | 玩家接受任務後，進度 3、0 回到原始執行碼。可見世界狀態與切換前相同，玩家持有鑰匙，重連可從第 3 筆裁決繼續推進到第 4 步。另一世界仍為 0。第一份停機快照保持原摘要。 |

執行檔 SHA-256 前八位在 Windows 為 `2c53127e → 861a4088`，在 Linux 為 `63b8f450 → f81eb6b1`。兩端從新建置實取的六欄交握與原版一致。新索引在 `.runtime/m20/handover-compat/candidate/packages/index.json`，SHA-256 為 `695f1c4eadc6128c7db7f06a4f45c9f497af7ac848298dc0d91f5d90abf2cc70`。原始驗收記錄在同一輸出根的 `handover-windows.json` 與 `handover-linux.json`。

適用範圍限於這次不影響模擬的管理功能更新。玩家包中的客戶端由測試管理者在允許加入時直接連線。沒有改動原生端點權限，未驗證跨模擬契約遷移、異機服務調度或實體斷電。

## 新增的管理功能

診斷版透過 `b3d-server --schema` 的 `diagnostics` 宣告 `--checkpoint-summary`。管理者可對指定的原生權威檢查點執行下列命令。此命令只讀取檔案，不連入場次或啟動專服。

```text
b3d-server --checkpoint-summary <資料根>/network/checkpoint.json
```

先依原生儲存格式重算狀態 SHA-256，與快照的內部摘要比對。若不符，以 `REVISION_CONFLICT` 拒絕。通過後回報每個實例的世界 ID、tick、是否活動、連線數、排隊輸入數及移交保留數量。所有世界都停機且沒有連線、排隊輸入和移交保留時，`clean_stop` 才為真。這個欄位只描述快照，不代表此時無人持有權威鎖。請用管理器的交接程序執行切換。

## 保持模擬契約的方式

從[先前獨立重建](M20_REBUILD.md)的 `.runtime/headless20-repro/sources.zip` 與對應的 `sources.json` 逐項核對 361 個來源檔，將[診斷邏輯](../../scripts/m20_checkpoint_summary.inc)加入隔離副本的 `game/network/server.cpp`。其餘 360 個檔案保持原狀，沒有修改現行開發中的遊戲原始碼。

舊版 `network/module.cmake` 已將 `server.cpp` 排除在模擬指紋之外。程式入口的管理命令不進入世界推進、狀態寫入及交握計算。每端由 CMake 和 Ninja 產生新建置，再由專服啟動預設世界取得 `handshake.json`。不能自行指定模擬指紋，不能將前一版的交握檔複製到新候選。

## 重現方式

使用新的輸出根。下文以 `.runtime/m20/handover-compat` 為例。每端使用最多兩個並行編譯工作。Windows 開發環境使用 MSVC 19.44，WSL Ubuntu 使用 Clang 21.1。

先在專案根目錄用 PowerShell [產生隔離來源](../../scripts/m20_compatible_source.py)並建立 Windows 專服。

```powershell
$run = '.runtime/m20/handover-compat'
python -B scripts/m20_compatible_source.py "$run/src"
& .\scripts\build_game.ps1 -EnvironmentOnly
cmake -S "$run/src/game" -B "$run/windows" -G Ninja -DB3D_SERVER_ONLY=ON -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER:FILEPATH="$((Get-Command cl.exe).Source)"
cmake --build "$run/windows" --parallel 2 --target b3d-server b3d-client
python -B scripts/check_m20_headless.py "$run/windows" --handshake "$run/windows/handshake.json"
```

於 WSL 對同一份來源建置，目錄須能保留可執行位元。

```sh
set -eu
run=.runtime/m20/handover-compat
build=$(mktemp -d /tmp/b3d-handover-build-XXXXXXXX)
cmake -S "$run/src/game/linux" -B "$build" -G Ninja -DB3D_SERVER_ONLY=ON -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=clang++
cmake --build "$build" --parallel 2 --target b3d-server b3d-client
python3 -B scripts/check_m20_headless.py "$build" --handshake "$build/handshake.json"
mkdir "$run/linux"
cp "$build/b3d-server" "$build/b3d-client" "$build/handshake.json" "$build/b3d-modules.txt" "$build/CMakeCache.txt" "$build/build.ninja" "$run/linux/"
```

在 Windows 執行 `python -B scripts/m20_compatible_package.py --root .runtime/m20/handover-compat`。[封裝腳本](../../scripts/m20_compatible_package.py)先驗證兩端交握及執行碼確有變動，再核對原版包中的安裝工具，透過 `m20_candidate.py --products server` 完成標準的規劃、建置、檢驗及查詢。候選索引及壓縮檔位於輸出根的 `candidate/packages/`。不同工作空間的候選身分及索引摘要會不同。

在兩端各執行一次[交接驗收](../../scripts/check_m20_compatible_handover.py)，用已解開的本機交付版管理器和本次受控建置回報的索引摘要。將 `<平台>` 換成 `windows` 或 `linux`，Linux 使用 `python3`。最後執行[跨平台核對](../../scripts/m20_compatible_report.py)。

```text
python -B scripts/check_m20_compatible_handover.py --controller <管理器執行檔> --index .runtime/m20/handover-compat/candidate/packages/index.json --index-sha256 <本次索引摘要> --report .runtime/m20/handover-compat/handover-<平台>.json
python -B scripts/m20_compatible_report.py .runtime/m20/handover-compat .runtime/m20/handover-compat/recheck.json
```
