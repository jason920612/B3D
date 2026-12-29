# M20 本機封裝與重建比對

由 [M20](M20.md) 的 `game.release.build` 建立本機候選。核對時保留原始 `index.json` 及同目錄各包，另在新目錄輸出報告。下列操作不啟動包內程式，也不更改發行通道。

## 清單與範圍

- `index.json` 的每個 `packages[]` 項目記錄產品、平台、檔名、建置 ID、封裝大小、整包與清單 SHA-256。每 4 MiB 壓縮內容保留一筆位移、實際長度與摘要，最後一塊可更短。
- `manifest.json` 的 `files[]` 逐一記錄相對路徑、位元組數、SHA-256、整數模式與元件。清單本身由外層索引核對。封裝前拒收絕對路徑、連結、跨平台名稱碰撞、已知憑證與除錯資料。只收集上層建置計畫選入的產品檔。檔名檢查無法代替逐項內容與權利審核。
- `NOTICE.md`、`notices/components.json`、`notices/spdx.json` 列出已盤點元件。包內附鎖定的 nlohmann/json 3.11.3 單檔標頭與 MIT 授權。啟用 Lua 時另附 Lua 5.4.8 核心實際收錄的 C 原始碼、標頭及 MIT 授權。Windows 編輯器私有 Python 和 Tk 原有授權保留在執行環境中。個別來源未核定時標明 `NOASSERTION`，`rights_pending` 列出需審閱的產品檔。
- `notices/provenance.json` 記錄本機封裝參數、工具版本、附件摘要與產品輸入檔摘要。此紀錄未經簽署，未證明上游二進位的完整編譯過程。自有程式與素材、Python/Tk、工具鏈執行期及其他動態相依項的完整散布審核仍待完成。`external_distribution` 固定為 `false`。

Windows ZIP 採 Deflate 預設等級，檔案日期固定為 1980-01-01。Linux 採 PAX tar 與 gzip 等級 6，時間、UID、GID 固定為零。兩者都按相對路徑排序，執行檔及直譯器腳本記為 0755，其餘檔案為 0644。每次先重開暫存封裝，核對所有成員和外層摘要，再以同一檔案系統的硬連結建立成品。若同名成品已存在，只有內容相同才能重用。

## A05 重現步驟

由專案根目錄使用 Python 3.11 以上執行。將 `$index` 指向本機可信的發行索引。索引摘要可查出意外損壞，無法證明發行者身分。

```powershell
$index = '.runtime/m20/archive-a05/index.json'
python scripts/m20_archive_check.py --index $index --output .runtime/m20/repack-result
```

預設 `repack-only` 先驗原包，從中取出產品內容，在兩份獨立暫存目錄重封。這一步只驗封裝可重現性。若已用相同工具與輸入在不同建置目錄編譯、安裝兩次，請加上 `--stages`。每個根目錄下按 `<platform>/<product>/` 放入和原包相同範圍的產品檔，排除封裝器自動產生的清單及附件。可用 `--product sdk` 限制指定產品。

```powershell
$base = '.runtime/m20/archive-a05'
python scripts/m20_archive_check.py --index "$base/index.json" --stages "$base/stage" "$base/stage-b" --output .runtime/m20/rebuild-result
```

輸出 `archive-report.json` 的 `same_bytes` 要求兩次重建與原始封裝三者完全相同。`differences` 列出兩次重建之間的逐檔差異，`against_original` 分別對照原包，不排除二進位。報告另記錄兩種暫存副本的故障。第一份拿掉授權原文，第二份變更產品檔一個位元。先核對原始外層索引，再只重算壓縮包的外層摘要與容量，確認原始清單仍能檢出差異。原包不變。

## 本機證據

在 Windows 10.0.26200、Python 3.11.9、zlib 1.3.1，以兩平台 CMake `sdk` 安裝元件產生測試索引 `b1bd117a59e74b93603f979c184c84bb10c4ed359afce65af1fad60cd0ef3d88`。範圍限於 [SDK](M20_SDK.md) 元件，不含安裝工具。原始索引、兩包及 `report/archive-report.json` 位於本機 `.runtime/m20/archive-a05/`。

| 產品 | 位元組 | 封裝 SHA-256 |
|---|---:|---|
| Windows SDK ZIP | 321667 | `c6f488609a7a01a35c7fef35733a8def164ddfe541a1c63af1596d1539e40a60` |
| Linux SDK tar.gz | 204090 | `2505fa210fe21364b5fcff060f80efcf33e69155b4b1f7429c211a99970e70e7` |

兩包各列 16 檔，重封兩次均與原包相同。移除 `notices/nlohmann/LICENSE.MIT` 及改動 `example/check.cpp` 都被外部摘要和內部檢驗分別拒絕。缺平台實機、通道拒絕與其餘產品的結果須另由發行流程驗證，這份報告不構成完整 A05 驗收。

另以 Ninja、CMake Release 從 `game/release/sdk` 配置第二個建置目錄，使用 `cmake --install <build> --component sdk --prefix <stage>/<platform>/sdk` 收集材料。兩組各自建置的結果保存在 `report-build/archive-report.json`，比對因 Windows 差異回傳退出碼 1。

- Ubuntu WSL 的 Clang 21.1.8 重新編譯後，Linux 包與原包完全相同。
- MSVC 19.44.35228 重新編譯後，Windows 的 `b3d-sdk.exe` 相同，`lib/b3d_sdk.lib` 從 7116 變成 7132 位元組。檢視兩份靜態庫可見成員時間戳不同，內含的 `host.cpp.obj` 絕對路徑分別經過 `sdk-win` 與 `archive-a05/build-win`。這項差異連帶改變 `notices/provenance.json` 的輸入摘要，其他列檔相同。兩份庫均保留完整內容，未認定差異可接受。
