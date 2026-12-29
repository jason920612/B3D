# M20 私有符號歸檔

重現一次問題時，先用已核對的產品清單識別 `build_id` 和二進位檔，再從私有目錄取出相符符號。依賴是 CMake 3.25 以上、Ninja、Python 3.11 以上，以及 Windows 的 MSVC 和 LLVM 工具或 Linux 的 Clang 和 GNU binutils。只有授權診斷人員可存取建置目錄、符號庫與收據。PDB 與 DWARF 可能包含完整建置路徑和來源資訊，這些檔案禁止置入產品包、原始碼庫及公開報告。

## 選用符號建置

使用新的私有建置目錄。經 [CMake 選配檔](../../scripts/m20_symbols.cmake)啟用符號時，連結結果會改變，必須重新封裝、記錄摘要並重新驗收。現有 Headland 建置未使用這個選項。查驗原 Windows 專服沒有 RSDS，原 Linux 專服有 ELF 建置識別碼及符號表但沒有 DWARF 行號，無法從其他版本補回可靠的對應。

以下範例僅編譯原生安裝器。在專案根目錄執行，建置目錄沿用所在帳號的私人存取權限。Windows 先確認 `llvm-readobj.exe` 與 `llvm-pdbutil.exe` 在受信任的 PATH 上。

```powershell
. ./scripts/build_m6.ps1 -EnvironmentOnly
$cfg = (Resolve-Path scripts/m20_symbols.cmake).Path.Replace('\','/')
$build = Join-Path $env:LOCALAPPDATA ('B3D-install-' + [guid]::NewGuid())
cmake -S game/release/install -B $build -G Ninja -DCMAKE_BUILD_TYPE=Release "-DCMAKE_PROJECT_INCLUDE=$cfg"
cmake --build $build --parallel 1 --target b3d-install
python -B scripts/check_m20_symbols.py $build --output "$build/checked.json"
```

```bash
set -eu
umask 077
build=$(mktemp -d)
cmake -S game/release/install -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=clang++ "-DCMAKE_PROJECT_INCLUDE=$PWD/scripts/m20_symbols.cmake"
cmake --build "$build" --parallel 1 --target b3d-install
python3 -B scripts/check_m20_symbols.py "$build" --output "$build/checked.json"
```

Windows 使用 `/Z7` 與 `/DEBUG:FULL`，PE 的 CodeView 只保留 PDB 檔名。Linux 使用 `-g1`，連結後以 `objcopy` 保留獨立除錯檔、移除原件的 DWARF 區段並加入只含檔名和 CRC 的 GNU debuglink。私有檔位於建置目錄下的 `private-symbols/`。此選項處理頂層 B3D 原生目標。安裝器及 SDK 用各自的獨立 CMake 專案建置。提供給開發者的靜態 SDK 程式庫不開啟此功能。

## 依建置與成員歸檔

1. 用現有的[封裝流程](M20_LOCAL.md)只收集產品所需的檔案，獨立核對發行索引、原包和清單摘要。下例的 `MANIFEST_SHA256` 取自該產品在已核准索引中的 `manifest_digest`。核對工具不會代為授權發行。
2. 由管理者提供已存在且僅授權人員可讀寫的本機符號庫。與產品目錄和程式碼庫分離。Linux 限目前帳號擁有，群組與其他使用者無權。Windows 採用管理者事前配置的私人 ACL，本工具不會修改權限。
3. 對每個需要診斷的原生成員執行[歸檔指令](../../scripts/m20_symbols.py)。`--member` 是清單內原始大小寫及相對路徑，`--binary` 是該檔案的本機副本。下例假設 Linux 產品的安裝器位於產品根目錄，符號檔由同一次連結產生。

```bash
python3 -B scripts/m20_symbols.py archive \
  --store "$STORE" --manifest "$PACKAGE/manifest.json" --manifest-sha256 "$MANIFEST_SHA256" \
  --member b3d-install --binary "$PACKAGE/b3d-install" --symbol "$build/private-symbols/b3d-install.debug"
```

以獨立可信管道保存成功回覆中的 `result.receipt_sha256`。私有目錄鍵為 `<build_id>/<platform>/<binary_sha256>/`，其中包含原始符號檔及 `receipt.json`。同一份產品含多個程式時分別儲存。已存在的紀錄拒絕覆寫。下次使用前需再次比對二進位檔、收據、符號檔及原生識別碼。

```bash
python3 -B scripts/m20_symbols.py verify \
  --store "$STORE" --manifest "$PACKAGE/manifest.json" --manifest-sha256 "$MANIFEST_SHA256" \
  --member b3d-install --binary "$PACKAGE/b3d-install" --receipt-sha256 "$RECEIPT_SHA256"
```

Windows 改用 `python`，以清單實際的 `b3d-install.exe` 和同版 `private-symbols/b3d-install.pdb` 執行相同兩個操作。歸檔前確認 Windows PDB GUID、age 和未剝除狀態，或核對 Linux ELF build-id、DWARF 行號及原件記錄的 debuglink CRC。這些識別碼只用於對應同次建置，信任仍依獨立取得的檔案摘要。

## 實測範圍

[驗收工具](../../scripts/check_m20_symbols.py)在 Windows 與同機 WSL2 各使用真正的安裝器及 M20 封裝器建立只含安裝器的 server 類型測試包。兩端均可執行 capabilities，讀回 install.cpp 行號，建立私有歸檔並重新查驗。對[兩端摘要](M20_SYMBOLS.json)中的每個案例，錯誤清單、錯誤成員、符號檔名不符、重複歸檔、收據不符、符號資料變動及把符號放入產品均被拒絕。原封測試包維持相同摘要。測試用的私有庫位於短生命週期的臨時目錄，測後移除。

本次未完成四種產品含符號的整套重編、跨目錄重現、正式發行或實機故障診斷。不要把測試包當成可安裝的專服。
