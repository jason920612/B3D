# M20-A05 從編譯輸出核對八包

## 17b4d51a 重建結果

[逐包摘要](M20_REPRO.json)記錄兩個工作空間的完整發行 ID、各包差異和原始報告摘要。使用相同的開發機與既有工具鏈，Windows 和 WSL Ubuntu 各自建立空白建置目錄。未重用原版的物件檔。第三方直譯器、編譯器、系統函式庫與驅動沿用本機安裝。

| 組別 | 核對結果 | 本機證據 |
|---|---|---|
| Windows 宿主及玩家 | 302 份來源與建置清單內 45 項產物相同，17 個入包輸入相同 | `.runtime/m20/repro-win/repro-report.json` |
| Linux 宿主及玩家 | 12 個非快取輸出一致。快取保留各自的建置路徑及編譯器設定寫法 | `.runtime/m20/repro-linux-evidence/comparison.json` |
| 雙端連線程式 | 兩個伺服器、兩個原生客戶端、兩份交握檔各與原版相同 | `.runtime/headless20-repro/comparison.json` |
| 安裝器 | 兩端各自重編，核對八份來源及兩個正式執行檔 | `.runtime/m20/repro-install/fresh/report.json` |
| 編輯器 | 從本機 Python 與 Tk 重新蒐集 1,978 檔，從腳本重建 Linux 啟動器 | `.runtime/m20/repro-support/editor-proof/report.json` |
| SDK | 兩平台各 10 檔。直接用最新文件各有 1 檔差異。原文件在發行後新增驗收段落。從目前原始碼取出前 2,728 位元組，核對兩份原清單 SHA-256 完全一致後，使用隔離來源重新建置，各 10 檔全部相符 | `.runtime/m20/repro-support/SDK-REPRO.md` |

重新打包產生另一個本機索引 `3fac6347`。兩次封裝各自產生快速入門文件。八包合計 2,307 個產品檔相同。新工作空間 ID、基礎版次、建置路徑和 CMake 快取改變，進而改變計畫及原先的內建世界版次。每包清單中的建置、計畫、世界識別欄位和兩個附件 `notices/provenance.json`、`notices/spdx.json` 不同。兩份原始索引和壓縮包均有差異，保留原狀。改用第一份發行資料比較兩棵獨立產物樹時，八包均再現第一版壓縮檔的完整摘要。沒有排除二進位檔。

後續修正讓 CMake 快取只影響建置計畫，內建世界摘要不再包含快取。相同兩組實際輸入重新規劃後，世界摘要皆為 `654ad9ad2e74bc97a31bc640d16cebc3a9241fa0b402c442f738b42980dccb47`，兩個計畫 ID 仍不同，詳見 `.runtime/m20/repro-plans.json`。原索引不變。修改程式檔時世界摘要仍會改變。

在保有兩套建置與原始資料的工作區，用下列指令另存新報告。雙索引比較預期退出 1，原因是兩份發行身分不同。出現 2 表示無法完成，應先調查。最後的摘要工具另核對兩份原始計畫、各包雜湊、故障拒絕和重封結果。

```powershell
$base = '.runtime/m20'
python scripts/m20_rebuild.py --index "$base/beacon/packages/index.json" --rebuilt-index "$base/repro/packages/index.json" --inputs "$base/pkg-beacon" "$base/pkg-repro" --output "$base/recheck-pair"
if ($LASTEXITCODE -gt 1) { throw '無法核對兩組輸入' }
python scripts/m20_archive_check.py --index "$base/beacon/packages/index.json" --stages "$base/recheck-pair/A" "$base/recheck-pair/B" --output "$base/recheck-archives"
python scripts/m20_repro_report.py "$base/beacon" "$base/repro" "$base/recheck-pair/rebuild.json" "$base/recheck-archives/archive-report.json" "$base/recheck-summary.json"
```

## 操作原理

[封裝比對](M20_ARCHIVE.md)的 `--stages` 需要兩個依平台及產品分開的目錄。[轉換工具](../../scripts/m20_rebuild.py)接受一至兩個 `m20_refresh.py` 輸出根，每個根下要有 `windows/` 及 `linux/`。請保留舊包與原始索引，將輸出放在另一個全新目錄。工具不重編、執行或修改任何產品，也不變更通道。

## 先核對既有輸入

從專案根執行下列指令，`$run` 每次使用新的目錄名稱。

```powershell
$base = '.runtime/m20'
$index = "$base/harbor/packages/index.json"
$run = "$base/rebuild-check"
python -B scripts/m20_rebuild.py --index $index --inputs "$base/pkg-harbor" --output $run
```

產物為 `$run/A/<platform>/<product>/` 及 `$run/rebuild.json`。每一包先經原索引、整包及逐檔核對。產品檔採用 `b3d.m20.inputs` 的分類和命名，例如將 `b3d-island` 複製為 `b3d-player`，依實際後端收集著色器，並保留各產品的安裝程式。轉換用獨立副本，來源缺檔時不從舊包補檔。

封裝階段生成的 `QUICKSTART.txt` 取用各自參考包已驗證的版本，列在 `fixed_from_reference`。非內建世界另傳 `--assets <遊戲分支的 assets 目錄>`，工具以 `m20.world_data` 讀取和核對原版世界。只給一份索引時兩組共用說明與這些世界資料，因此不能據此推論說明產生器或世界編譯可重現。

## 比較兩份建置

請先讓兩組編譯輸出分別經過 `m20_refresh.py`，並保留各自的來源鎖、工具版本和建置日誌。若兩組都準備完成，可一次轉為 `A/` 與 `B/`。

```powershell
$pair = "$base/rebuild-pair"
python -B scripts/m20_rebuild.py --index $index --inputs "$base/pkg-a" "$base/pkg-b" --output $pair
if ($LASTEXITCODE -gt 1) { throw '產品輸入不完整' }
python -B scripts/m20_archive_check.py --index $index --stages "$pair/A" "$pair/B" --output "$base/rebuild-archives"
```

兩組分開轉換時，`--stages` 也可以指定兩個不同輸出的 `A` 目錄。轉換工具退出碼 0 表示兩組產品檔與存檔格式都符合參考版，1 表示轉換完成但有差異，2 表示無法完成。遇到 1 可繼續核對封裝差異。原始 `CMakeCache.txt` 等建置標記只記摘要，這些檔不隨包出貨。

- `against_reference` 左欄為原包，右欄為指定輸入。`between_inputs` 左欄為 A，右欄為 B。比對含檔名、內容摘要、長度、封裝模式和元件。報告也列出各組完整清單摘要與可取得的 refresh 命令。
- `m20_archive_check.py` 使用原包中繼資料重新封裝，另報壓縮包及授權附件等差異。兩次輸入相同但與舊版相異時，仍會回報未符合原版。
- `m20_refresh.py` 會沿用前版 SDK 及部分執行環境，未提供新網路元件或安裝器時也沿用前版。兩個不同輸入目錄本身不能證明每一項都重新編譯，故 `independent_compilation_verified` 固定為 `false`。簽發、通道與實機驗收另行記錄。

## 比對兩份已產生的發行索引

若兩次已各自完成封裝，加入 `--rebuilt-index`。工具各自驗證八包及索引，A 使用 `--index` 的說明，B 只取新索引的說明。若外部世界版本不同，另傳 `--rebuilt-assets` 指向 B 的資產根目錄。輸出的 A、B 仍可交給 `--stages` 進行固定中繼資料的重封實驗。原始兩份索引與包的差異以本次 `rebuild.json` 為準。

```powershell
$base = '.runtime/m20'
python -B scripts/m20_rebuild.py --index "$base/walk/packages/index.json" --rebuilt-index "$base/harbor/packages/index.json" --inputs "$base/pkg-walk" "$base/pkg-harbor" --output "$base/rebuild-both"
```

- `matches_reference_payload` 表示兩套輸入及存檔格式分別符合各自參考包。`same_payload` 表示兩版原包的產品檔相同，含說明檔。`same_archives` 和 `same_index` 分別比較整組封裝與原始索引的位元組摘要。只有各自符合且兩版封裝與索引都相同才回傳 0。完成比對且有差異回傳 1，無法完成回傳 2。
- `index_metadata` 及各包 `between_packages.manifest_metadata` 把計畫及工作空間版次放在 `plan`，世界鎖、目標和入口放在 `worlds`，其餘欄位放在 `other`。每筆以 JSON Pointer 指出位置，缺少左或右欄代表新增或刪除。索引順序另見 `index_package_order`。
- 每包 `between_packages.index_record` 列出該包的原始索引差異，含清單與分塊摘要。清單列檔依相對路徑核對完整紀錄，產品檔變更列在 `payload`，其餘檔案含 NOTICE、原始碼、授權及來源紀錄列在 `attachments`。JSON 附件內容再以 `attachment_fields` 展開，清單順序變動列在 `manifest_file_order`。即使只變更 JSON 排版或壓縮參數，原始摘要仍會顯示差異。

## 本機核對紀錄

本機 `.runtime/m20/rebuild-harbor/rebuild.json` 使用 `pkg-harbor` 比對 `harbor/packages/index.json`，發行 ID 為 `67d3b968251a10c039ebb407f85ecbd0d29270eb4907ca7b30c00c7b133d90b9`。Linux 的 editor、player、sdk、server 依序為 133、8、12、4 檔，Windows 依序為 2116、10、12、4 檔。共 2299 檔含八份固定說明，產品內容及存檔格式均相符。

另用 `--inputs .runtime/m20/pkg-walk .runtime/m20/pkg-harbor` 測試兩個不同版本。結果在 `.runtime/m20/rebuild-walk-harbor/rebuild.json`，共 45 筆產品差異，逐筆與既有 `harbor/comparison.json` 的檔名及前後紀錄相同。兩平台 SDK 均無差異，將這組 A、B 傳給封裝比對工具並指定 `--product sdk`，所得兩包均與參考版完全相同，詳見 `.runtime/m20/rebuild-walk-harbor-sdk/archive-report.json`。這是轉換與差異偵測驗證，未驗證同版獨立重編。

以 `walk` 和 `harbor` 兩份原始索引執行雙索引比對，結果在 `.runtime/m20/rebuild-index-pair/rebuild.json`。兩組各八包的輸入皆符合各自的包。兩個版本之間的 45 筆產品差異及 18 筆附件差異與先前 `harbor/comparison.json` 逐筆一致，退出碼為 1。索引另有兩筆計畫或版次差異、一筆世界差異及兩筆其他差異。
