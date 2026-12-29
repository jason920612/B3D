# M20 原生模組 SDK

這個離線套件供開發者自行編譯和驗證 [模組 ABI](MODULES.md) 的 `b3d.counter/1`。在本機可信的目錄解壓後，用同一平台的 C++23 工具鏈開啟終端。使用者不需要 B3D 工作樹、Blender 或 Python。SDK 不會把新模組登錄到引擎工作程序。正式引擎仍只接受引擎建置時鎖定的模組。

| 平台 | 工具 |
|---|---|
| Windows x64 | MSVC 2022 x64 開發者終端、Windows SDK、CMake 3.25 以上和 Ninja |
| Linux x64 | Clang 21、C++23 標準程式庫、CMake 3.25 以上和 Ninja、libcrypto.so.3、啟用 /proc 和 memfd |

先用 `capabilities` 與 `schema` 查詢角色、版本、命令與位置參數。用 `doctor` 檢查命令能否執行。實際的標頭、連結庫、編譯及測試相容性由 `build` 驗證。每次指定空目錄或新目錄。標準輸出是一行 JSON，建置記錄和工具說明走標準錯誤。

## Windows

```powershell
.\b3d-sdk.exe capabilities
.\b3d-sdk.exe schema
.\b3d-sdk.exe doctor
$out = Join-Path $env:TEMP ("B3D SDK " + [guid]::NewGuid())
.\b3d-sdk.exe build $out
$good = "$out\counter.dll"
$bad = "$out\incompatible.dll"
$sha = (Get-FileHash $good).Hash.ToLowerInvariant()
$other = (Get-FileHash $bad).Hash.ToLowerInvariant()
.\b3d-sdk.exe inspect $good $sha
.\b3d-sdk.exe run $good $sha
.\b3d-sdk.exe run $good $sha $bad $other
```

## Linux

```bash
./b3d-sdk capabilities
./b3d-sdk schema
./b3d-sdk doctor
out=$(mktemp -d)
./b3d-sdk build "$out"
good="$out/counter.so"
bad="$out/incompatible.so"
sha=$(sha256sum "$good" | cut -d' ' -f1)
other=$(sha256sum "$bad" | cut -d' ' -f1)
./b3d-sdk inspect "$good" "$sha"
./b3d-sdk run "$good" "$sha"
./b3d-sdk run "$good" "$sha" "$bad" "$other"
```

## 判讀與修改

- `include/abi.hpp` 定義查詢入口、結構布局與狀態碼，`include/host.hpp` 和 `lib/` 提供本機宿主。範例的 `check.cpp` 靜態連結宿主，建置完成會透過 CTest 實際呼叫它。可將整個 `example/` 複製到自己的新目錄，修改 `counter.cpp`，以 `b3d-sdk build <新的輸出目錄> <範例副本目錄>` 重建。
- `inspect` 核對指定的 SHA-256 後載入並查詢模組。只使用自己信任的程式、範例和開發工具。載入原生模組會在目前權限執行程式，摘要只能核對內容，不能證明授權。請勿為未知檔案就地取摘要再載入。
- 內附相容版由 40 出發，每步輸入 1，模組再加 1，前後為 42、44，排空後保存 44。可選的候選參數只在兩步之間探測相容性。最後一行預期以非零狀態結束，`error.details.candidate_error.details.actual_major` 為 2，宿主要求 1。同一作用中實例的 `error.details.saved` 仍為 44。

## M20-A03 雙平台實測

候選 `17b4d51a` 的 Windows x64 與 WSL2 Ubuntu x64 SDK 各執行九條命令。兩端從發行索引核對並解壓各自的封裝，把範例複製到 SDK 外的目錄，再透過 SDK 編譯外部模組。兩端的 `sdk_consumer` 均通過。宿主拒絕 ABI 2 候選後，原模組仍由 42 推進到 44 並保存。給不相符的 SHA-256 時，`inspect` 在 `sha256` 階段拒絕。重新執行相容模組仍保存 44。

原始紀錄位於 `.runtime/m20/beacon/sdk-windows/` 和 `.runtime/m20/beacon/sdk-linux/`，各含 `report.json`、逐條 JSON 回應與工具日誌。兩個環境共用一部開發機，尚待乾淨主機驗收。下列重現命令使用 Python 管理證據，SDK 本身仍可按上節直接執行。請在專案根目錄用新的輸出目錄執行。

```powershell
$rid = '17b4d51a1b7a5f2178ea390d7e80e369f1bf8f33bd3a8f33aae17f1ca42219b3'
$index = 'dist/B3D-M20-preview-17b4d51a/index.json'
./scripts/build_game.ps1 -EnvironmentOnly
python scripts/m20_sdk.py $index .runtime/m20/beacon-check-windows --release-id $rid
wsl -d Ubuntu -- python3 scripts/m20_sdk.py $index .runtime/m20/beacon-check-linux --release-id $rid
```
