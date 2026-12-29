# M20-A07、A08 本機安裝故障回復

以下測試從本機索引開始。下載前的簽章檢查、HTTPS 與中斷續傳另見[可攜更新器](M20_UPDATE.md)和[驗收摘要](M20_UPDATE_RESULTS.json)。

## beacon 包內正式工具

本次直接使用 beacon 玩家包內的正式安裝器處理 graphics → beacon。四組實驗共通過 134 次安裝呼叫、24 次玩家啟動。只有需要中斷的 14 次命令使用獨立測試工具。兩平台測試版未裝入產品包。

八份產品清單中的安裝器摘要與下節驗證的獨立建置相同。Windows 正式工具 SHA-256 前綴為 `163de3830bd8`，Linux 為 `27f24e973398`。兩者 `test_build=false`，提供 `remove_recovery`。建置設定、來源及先前驗收摘要可查 `.runtime/m20/reclaim/beacon-installer-inputs.json`。以下報告位於 `.runtime/m20/beacon/`。

| 對照 | Windows x64 | WSL Ubuntu x64 | 每端結果 |
|---|---|---|---|
| 無中斷 | `fault-win-basic.json` | `fault-linux-basic.json` | 23 次命令，正常移除，保留試啟動失敗的合成目錄 |
| 七處程序中斷 | `fault-win.json` | `fault-linux.json` | 44 次命令，復原後移除已證實所有權的目錄，保留三個未登錄目錄 |

更動索引位元組、刪除玩家副本或同大小修改執行檔均遭拒絕。Windows 所需預算為 9,215,726 位元組，Linux 為 11,668,658 位元組。兩端預算為零或少一位元組時都拒絕更新，恰好足夠時則可升級。合成包首次試啟動失敗時，舊版仍完整可用。

兩端的更新複製中斷、更新切換前、回退切換前、移除切換前均保留原指標。三次切換後中斷均依新收據顯示提交成功。移除重送前的六種保留測試涵蓋安裝根搬移、使用者新增存檔、開啟中的檔案、執行中的程式、同名同內容替換和檔案異動。恢復可核對的原目錄並關閉引用後，同鍵重送完成清理，`physical_removal=true`。試啟動失敗和兩次未提交的更新目錄仍保留。每組都從舊版第 300 步升級存檔副本，重開、回退及移除後均達到相同返港摘要，兩份進度均保留。

### 重現 beacon 故障測試

`--new-index` 和 `--new-index-sha256` 必須一起提供。採用候選的 `離線 測試/<平台>/player`，另有解壓位置可用 `--new-player` 指定。未指定新索引時仍走下方 graphics → harbor 舊實驗。重跑不含中斷的對照組時省略 `--fault-installer`，各次都請選用新報告路徑。以下命令從專案根的 PowerShell 執行。

```powershell
$index = '.runtime/m20/beacon/packages/index.json'
$pin = '66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec'
python scripts/m20_fault.py --new-index $index --new-index-sha256 $pin --fault-installer .runtime/m20/reclaim/win-ON/b3d-install.exe --report .runtime/m20/beacon/repeat-fault-win.json
$linuxHome = (wsl -d Ubuntu --exec printenv HOME).Trim()
wsl -d Ubuntu --exec python3 scripts/m20_fault.py --new-index $index --new-index-sha256 $pin --fault-installer "$linuxHome/.cache/b3d-development/reclaim-ON/b3d-install" --report .runtime/m20/beacon/repeat-fault-linux.json
```

本次重驗未包含第一次實體刪檔後中斷或舊工具收據。相關處置見下節先前同一版工具的隔離測試。所有實驗的信任基礎為已知本機摘要，沒有驗證遠端簽章、網路續傳、整機斷電或實際磁碟耗盡。

## 後續版本的移除復原

本節記錄納入 beacon 前的獨立建置。graphics 與 harbor 的封裝、索引、正式程式和舊報告均未替換。原版行為見下方的「graphics → harbor 結果」。

移除若在 `after_switch` 中斷，先執行唯讀的 `game.install.inspect`。指標顯示 `committed`、最新交易仍為這筆移除且尚未開始清理時，使用原安裝根、原參數及相同的 `options.idempotency_key` 重送 `game.install.remove`。請保留原先的 `expected_release_id`。重送沿用原收據，不重新切換版本。勿另發移除指令指向保留目錄。

新版在變更指標之前保留安裝根絕對路徑、根目錄及其管理目錄身分、移除版本的清單摘要與全部檔案和目錄的身分摘要。重送時同時比對收據、指標、交易日誌和現存版本。只有目錄仍可證明屬於本次移除，且逐檔內容和權限檢查相符、無其他已登錄版本引用、無偵測到的活躍引用時才繼續。只處理該版清單中的成員及其空父目錄，不清掃其他殘留目錄。

| 回覆中的 `cleanup` | 處理 |
|---|---|
| `removed / verified_unreferenced` | 已確認移除。再次重送會回覆 `not_attempted / already_confirmed`，不會再次刪除。 |
| `retained` | 內容、檔案身分或獨佔存取檢查未通過。查看 `reason`，保留原件。若只是使用中，關閉程式後可在同一筆交易仍為最新時重送。 |
| `not_attempted / root_mismatch` 或 `no_ownership_record` | 原安裝根已變動或舊版未記錄所有權。不以同名目錄或相同內容作為刪除授權。 |
| `not_attempted / cleanup_interrupted_manual_review` | 已寫下 `cleanup_started` 或 `cleanup_incomplete`。部分檔案可能已刪除，保留剩餘內容交由管理者核對。 |

### 隔離實測

以下八份報告在 `.runtime/m20/reclaim/`。Windows x64 和 WSL Ubuntu x64 各完成四組，均通過。兩平台合計 282 次安裝呼叫及 48 次玩家啟動。每組都驗證移除後舊版可通關、返港摘要維持 `50d575e95345` 開頭、第一版和第二版外部存檔內容不變。

| Windows／Linux 報告 | 每端命令數 | 移除結果 |
|---|---:|---|
| `win-basic.json`、`linux-basic.json` | 23 | 正常移除，未登錄目錄只剩試啟動失敗的合成包。 |
| `win.json`、`linux.json` | 44 | 提交後中斷，先逐一測試拒絕條件。還原可核對的原目錄後以原鍵重送，實體版本目錄消失，`physical_removal=true`。其他三個未登錄目錄仍在。 |
| `win-legacy.json`、`linux-legacy.json` | 37 | 舊版工具中斷後由新版重送，因收據缺少所有權紀錄而保留目錄。 |
| `win-partial.json`、`linux-partial.json` | 37 | 刪除第一個清單檔案後強制中斷。重送兩次均未再更動剩餘檔案，日誌停在 `cleanup_started`。 |

兩份 44 次命令報告的 `refused` 記錄了六個保留情境。安裝根搬移後重送回覆 `root_mismatch`。新加的使用者存檔及內容修改均回覆 `changed_or_unmanaged_content`。已開啟的檔案回覆 `active_reference`，在該版本內執行中的另一個程序回覆 `active_or_unverifiable_reference`，同名且位元相同的替換目錄回覆 `identity_changed`。原版玩家和已轉換的進度分別位於版本目錄外。

### 重現新版實驗

沿用下方的獨立 CMake 命令，分別設定 `B3D_INSTALL_FAULT_TEST=OFF` 與 `ON`。Windows 建置根依次為 `.runtime/m20/reclaim/win-OFF` 和 `.runtime/m20/reclaim/win-ON`，WSL 則為 `~/.cache/b3d-development/reclaim-OFF` 和 `~/.cache/b3d-development/reclaim-ON`。新版未啟用中斷點的工具 SHA-256 前綴為 Windows `163de3830bd8` 和 Linux `27f24e973398`。新版啟用中斷點的工具前綴為 `86784ac2535a` 和 `22b79f132629`。

```powershell
python scripts/m20_fault.py --recovery-installer .runtime/m20/reclaim/win-OFF/b3d-install.exe --fault-installer .runtime/m20/reclaim/win-ON/b3d-install.exe --report .runtime/m20/reclaim/repeat-win.json
```

```bash
python3 scripts/m20_fault.py --recovery-installer ~/.cache/b3d-development/reclaim-OFF/b3d-install --fault-installer ~/.cache/b3d-development/reclaim-ON/b3d-install --report .runtime/m20/reclaim/repeat-linux.json
```

一般對照組省略 `--fault-installer`。部分移除組另加 `--partial-removal`。舊版收據組另加 `--legacy-receipt`，並將 `--fault-installer` 換成下方原版測試工具。每一組請使用新報告路徑。

Windows 刪除檔案時持有獨佔控制代碼並以該控制代碼操作。Linux 對一般檔案持有寫入租約，在已開啟的父目錄中先以不覆蓋方式改為唯一暫名，再核對裝置與 inode，才執行 `unlinkat`。無法取得租約或確認身分時保留。Linux 若在改名和刪除之間中斷，可能留下 `.removing-*` 暫名，須人工核對。測試假設使用者專屬安裝根及受信任的本機狀態檔，未驗證同權限程序刻意競爭替換路徑、網路磁碟、實機斷電或其他身分的全部引用。

## 原版安裝器實驗

**Windows x64 和 WSL Ubuntu x64 的四組本機實測均通過。** 使用 graphics 的正式安裝器和兩份實際解壓玩家包，另在每個平台獨立建置一支可注入中斷的測試工具。未改動包內程式。兩平台合計執行 120 次安裝命令與 24 次玩家啟動。14 次受控中斷均以狀態碼 91 結束，由正式工具重新讀取狀態並核對收據。測試範圍限於本機已固定摘要的索引與檔案。

## graphics → harbor 結果

以下報告位於 `.runtime/m20/harbor/`，另有 `fault-build-win.log` 和 `fault-build-linux.log` 記錄兩個獨立測試工具的建置。測試與正式工具的完整 SHA-256 位於各報告的 `fault` 和 `package`。

| 報告 | 安裝命令 | 玩家啟動 | 中斷次數 | 正式／測試工具 SHA-256 前綴 |
|---|---:|---:|---:|---|
| `fault-win-basic.json` | 23 | 6 | 0 | `d93d474b90a3`／未使用 |
| `fault-win.json` | 37 | 6 | 7 | `d93d474b90a3`／`bd089a3bfae7` |
| `fault-linux-basic.json` | 23 | 6 | 0 | `232b5a3f59d1`／未使用 |
| `fault-linux.json` | 37 | 6 | 7 | `232b5a3f59d1`／`3aab66b72e58` |

索引副本增加一個換行、玩家副本缺檔及同大小內容異動均遭拒絕，初始指標與日誌不變。Windows 實測更新預算需要 9,172,206 位元組，Linux 需要 11,600,538 位元組。兩端在預算為零和少一位元組時回覆 `RESOURCE_EXHAUSTED`，恰好滿足預算時則可更新。合成包的首次啟動失敗後，正式工具顯示完整的 graphics 舊版。

| 每平台各一次的中斷位置 | 正式工具重啟後選用版本 | 交易判定 |
|---|---|---|
| 更新，僅複製清單 | graphics | `previous_preserved`，未登錄目錄只有一份清單 |
| 更新，切換前 | graphics | `previous_preserved`，未登錄副本完整 |
| 更新，切換後 | harbor | `committed`，兩版均可用 |
| 回退，切換前 | harbor | `previous_preserved`，兩版均可用 |
| 回退，切換後 | graphics | `committed`，兩版均可用 |
| 移除，切換前 | graphics | `previous_preserved`，仍登錄兩版 |
| 移除，切換後 | graphics | `committed`，只登錄 graphics，harbor 目錄仍在磁碟 |

四組測試都從第 300 步的第一版進度轉換副本。新版完成任務、重開進度，回退和移除後舊版讀原檔通關，返港摘要均為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。兩份進度在後續操作中均保持原摘要。

**中斷後仍有空間未回收。** 正式對照組正常移除 harbor，僅保留合成試啟動失敗的未登錄目錄。故障組各保留四個目錄，分別來自合成試啟動失敗、更新複製中斷、更新切換前中斷及移除切換後中斷。這些目錄都不在可選版本集合內，重送已提交的交易也不會自動清除。這是清理測試暫存根之前的狀態，詳見 `retained` 和 `physical_removal`。

## 既有證據

報告相對於 `.runtime/m20/`。各檔的 `passed`、`commands`、`game` 可核對完整請求、程序結束碼、回應與存檔摘要。

| 範圍 | 既有報告 | 已觀察的結果 |
|---|---|---|
| A07 Windows 測試版安裝器 | `install-win.candidate-crash.json` | 兩個早期實際 SDK 包，24 次安裝命令通過。複製和切換前中斷保留舊版，切換後中斷顯示新版。 |
| A07 Windows 測試資料 | `test-install.json` | 26 次安裝命令通過，含無效執行檔的試啟動失敗。 |
| A07、A08 graphics → harbor 玩家 | `harbor/install-player-win.json`、`harbor/install-player-linux.json` | 兩端各 19 次安裝操作與 11 次玩家啟動通過。涵蓋錯誤預期摘要、預算不足、檔案損毀、真實存檔轉換、回退、移除和保留兩份進度。這些報告使用包內安裝工具，沒有注入中斷。 |

更多內容見 [本機安裝](M20_INSTALL.md) 和 [玩家存檔與回退](M20_SAVE.md)。

## 測試方法與判定

`scripts/m20_fault.py` 預設讀取 `.runtime/m20/{graphics,harbor}/packages/index.json` 與各自 `離線 測試/<platform>/player/`。程式內固定兩個已知索引的完整 SHA-256，依索引驗證玩家清單，再逐檔核對來源副本。兩個索引已變動時應先查明來源，不能靠修改預期值讓檢查通過。Linux 在原生暫存目錄依照清單恢復檔案權限。

每次建立獨立安裝根與外部玩家存檔，測試結束後清理這個暫存目錄。所有測試請指定新報告檔名，已存在的報告不會被覆蓋。故障只作用於本次測試子程序，沒有修改系統磁碟配置、既有解壓包或使用中的安裝。

| 情境 | 核對點 |
|---|---|
| 索引位元組改動、玩家檔案缺失、同大小內容異動 | 正式工具應回覆 `PERMISSION_DENIED`。程式核對狀態檔、交易日誌與未登錄目錄，確認拒絕發生在複製前。 |
| 容量臨界 | `max_bytes=0` 取得所需位元組，少一位元組仍應回覆 `RESOURCE_EXHAUSTED`。接著以剛好足夠的預算更新同一組包。 |
| 試啟動失敗 | 另建一份明確標示為測試資料的最小玩家包，清單與索引吻合，唯一檔案是無法執行的文字。應得到 `EXECUTION_FAILED`，最新日誌停在 `verified`，舊指標與舊存檔不變。 |
| 更新中斷 | 測試工具在 `copying` 複製清單後、`before_switch` 試啟動後及 `after_switch` 原子指標寫入後，以結束碼 91 終止。由包內正式工具重新查詢，各應得到 `previous_preserved`、`previous_preserved`、`committed`。 |
| 回退與移除中斷 | 各測 `before_switch` 和 `after_switch`。比較原子狀態檔、可用版本集合、交易號、收據和存檔。移除時除了目前版本，也檢查原有版本集合是否已取消登錄。 |
| 重送 | 同一操作沿用原請求的冪等鍵。提交前不得出現收據，提交後重送必須重放原交易，不能產生不同收據或重寫指標。 |
| 進度隔離 | graphics 玩家第 300 步存檔。harbor 轉為第二版副本並續玩、重開。回退後及移除後以舊版重開第一版，確認第 5,207 步返港結果一致且兩份外部檔案仍保持原摘要。 |

移除的 `after_switch` 介於取消登錄與實際清理之間。此處中斷後預期 `physical_removal=false`，原目錄出現在 `retained`，不再列為可用版本。重送原收據不會清理該目錄。無中斷的對照組則要求實體版本目錄已刪除。兩種狀態分別列證，不能宣稱中斷後已回收容量。

## 實測方式

從專案根執行，使用正常 Python 模式，不能以 `-O` 停用檢查。無注入版使用包內的正式工具，仍會檢查錯誤索引、檔案、容量、試啟動失敗和正常更新／回退／移除。完整模式需另外提供本機可信的故障測試版工具，其 `capabilities` 必須顯示相符平台與 `test_build=true`。僅指定中斷的命令改用該工具，後續重啟檢查、重送及試玩使用實際產品。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
cmake -S game/release/install -B .runtime/m20/fault-win -G Ninja -DCMAKE_BUILD_TYPE=Release -DB3D_INSTALL_FAULT_TEST=ON
cmake --build .runtime/m20/fault-win --target b3d-install --parallel 1
python scripts/m20_fault.py --report .runtime/m20/harbor/repeat-fault-win-basic.json
python scripts/m20_fault.py --fault-installer .runtime/m20/fault-win/b3d-install.exe --report .runtime/m20/harbor/repeat-fault-win.json
wsl -d Ubuntu --exec python3 scripts/m20_fault.py --report .runtime/m20/harbor/repeat-fault-linux-basic.json
```

兩平台包內工具皆未啟用中斷點。可在 WSL Ubuntu 的專案根獨立建置 Linux 測試版。勿將測試版安裝器放入發行包。

```bash
build="$HOME/.cache/b3d-development/m20-fault"
cmake -S game/release/install -B "$build" -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=clang++ -DB3D_INSTALL_FAULT_TEST=ON
cmake --build "$build" --target b3d-install --parallel 1
python3 scripts/m20_fault.py --fault-installer "$build/b3d-install" --report .runtime/m20/harbor/repeat-fault-linux.json
```

完成後先核對 `passed` 與 `injected`。只有 `injected=true` 的完整模式才要求七次受控中斷。各個 `commands` 包含輸入、工具類型、結束碼、原始輸出及狀態檔前後摘要。`checks` 保存每次重啟後的原子狀態、收據、日誌、保留項與存檔摘要。`game` 保存真實執行檔摘要及結果。失敗時也會保存截至失敗點的記錄和例外。

## 仍未涵蓋

索引信任使用本機預先固定的摘要。此實驗不驗證線上簽章、下載或續傳，不模擬整台電腦斷電、實體磁碟耗盡或底層檔案系統損壞。清單複製後的中斷只涵蓋本機安裝。試啟動失敗採用合成資料，沒有改動實際玩家包。A08 的共用塊引用回收、跨版本伺服器移交也不在本腳本驗收範圍內。
