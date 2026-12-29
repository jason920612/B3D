# M20-A03 獨立 SDK 驗收

本機檢查 [SDK 操作](M20_SDK.md) 的 C++23 工具鏈、CLI 與模組 ABI。兩次執行各自產生新目錄。測試器使用 Python 收集日誌，SDK 執行與建置本身沒有 Python 相依。

| 平台 | 本機環境 | 工具鏈 | CMake 安裝元件 |
|---|---|---|---|
| Windows x64 | Windows、Windows SDK 10.0.26100.0 | MSVC 19.44.35228.0、CMake 4.3.3、Ninja 1.13.2.git.kitware.jobserver-pipe-1 | 通過 |
| Linux x64 | WSL2 Ubuntu 26.04、OpenSSL 3.5.5 | Clang 21.1.8、CMake 4.2.3、Ninja 1.13.2 | 通過 |

從儲存庫根目錄選用尚未建立的建置與證據目錄。Windows 先呼叫 `& .\scripts\build_m6.ps1 -EnvironmentOnly`，Linux 使用 `export CXX=clang++`。獨立 SDK 元件可以在沒有其他遊戲模組的情況下建置。

```text
cmake -S game/release/sdk -B <build> -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build <build> --parallel 2
cmake --install <build> --prefix <sdk> --component sdk
python scripts/m20_sdk.py <sdk> <evidence>
```

元件測試使用 `release_id=null`。若從本地發行封裝驗證，先獨立取得要測的索引摘要，再指定索引檔與摘要。測試器核對索引、本機平台封裝、清單和內容後解壓，記錄該包的 `artifact_id`、`build_id`、`manifest_digest` 與 `release_id`。Linux 可用 `python3` 取代 `python`。

```text
python scripts/m20_sdk.py <index.json> <new-evidence> --release-id <release_id>
```

證據目錄中的 `report.json` 含命令、退出碼、平台和模組摘要。`02-doctor.log` 顯示工具版本與位置，`03-build.log` 含外部副本編譯及靜態庫消費者 CTest，`04-inspect.json` 顯示查詢結果，`06-run.json` 記錄同一個實例在候選 ABI 主版本 2 遭拒前後的 42、44 及最終保存值 44。`07-inspect.json` 驗證錯誤摘要被拒，`08-run.json` 確認相容版仍可重開。測試目錄與安裝目錄都包含中文與空格。

本機這兩組環境已有開發工具和 Python，尚需獨立乾淨測試機重新驗證正式候選。WSL2 的結果僅屬該 Linux 環境。SDK 測試不涵蓋其他三款產品、安裝器、正式簽核或對外發行。

## 本機候選紀錄

以下兩包均含安裝器，逐包經索引核對後執行 SDK 測試，通過上列 CLI、編譯、載入、拒絕與保存檢查。兩份索引各只有一個平台的 SDK。報告與來源索引位於本機 `.runtime/m20/`，不納入原始碼版控。

| 平台 | 索引與 release_id | 封裝 SHA-256 與報告 |
|---|---|---|
| Windows x64 | `windows-proof/packages/index.json` · `b6d95aa9b58387b43c407fcbd802e350f275545eeda6100aee3f3fe1804244b7` | `9dbfd28f26960e60d60fd8c56e0eea41de758682ca5241a26f3da3ff0dc3bdec` · `sdk-candidate-win/report.json` |
| Linux x64 | `linux-proof/packages/index.json` · `d3b9c48caaea3edbaad32bb202ef9c4edac8461397abeb156d76ca1c8c54ed01` | `19e8929bb1cd1111fc0014b3e4014ec11a3229f7418f39fcbc51d5280c60ecf5` · `sdk-candidate-linux/report.json` |

## A05 後續修正

上列 Windows 候選建置後，跨目錄比對發現靜態庫含物件絕對路徑與時間戳。新版 CMake 對 MSVC 靜態庫指定 `/experimental:deterministic`、`/pathmap` 和程式庫封裝器的 `/Brepro`。以兩個不同建置目錄重新產生 `b3d_sdk` 目標，`sdk-repro-1/b3d_sdk.lib` 與 `sdk-repro-2/b3d_sdk.lib` 的 SHA-256 均為 `1d16f7f07aa372c99625a594fd8fada3759cc73eb58d7194d38987c18155e750`。範例 `check.cpp` 連結修正後的靜態庫執行成功。保留原有候選與差異紀錄，完整封裝的跨目錄可重建性仍須另驗。
