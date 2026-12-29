# M20-A08 玩家存檔升級與回退

新版玩家會讀取 `island.save.1` 和 `island.save.2`，只寫入第二版。舊版仍能開啟第一版。請先檢查本機玩家的 `--capabilities`，確認 `save_format`、`readable_save_formats` 和 `--migrate-save`。早期只支援第一版的包不會提供這些欄位。

## 遷移進度

先離開正在寫入該存檔的遊戲。使用一個尚不存在的新檔名。下例在已解壓的新版 Windows 玩家目錄執行。Linux 以 `./b3d-player` 取代 `.\b3d-player.exe`，並使用 Linux 家目錄等支援私人檔案權限的位置。

```powershell
$old = "$env:LOCALAPPDATA\B3D\Island\quicksave.json"
$new = "$env:LOCALAPPDATA\B3D\Island\island.save.2\quicksave.json"
.\b3d-player.exe --migrate-save $old $new
if ($LASTEXITCODE -eq 0) { .\b3d-player.exe --load $new --save $new }
```

- 遷移成功會列出舊格式、新格式、世界、步數、任務階段及完整遊戲狀態摘要。這個命令不推進時間。原檔路徑、已存在的目的檔或不支援的來源版本會回覆 `REVISION_CONFLICT`，不覆蓋舊進度。
- 未指定檔名時，Windows 使用上例路徑，Linux 使用 `$XDG_DATA_HOME/b3d/island/`，未設定時為 `$HOME/.local/share/b3d/island/`。新版 F5 寫入 `island.save.2/quicksave.json`。F9 優先開啟新版檔，缺少新版才讀舊版 `quicksave.json`。舊檔損壞或版本不明時不會自動換成其他進度。
- 用 [b3d-install](M20_INSTALL.md) 切回舊版後，選用原始舊檔。舊版會拒絕第二版檔案，回退不會把新版進度轉回舊格式。請保留兩份進度。重新切回新版後，可載入當時的新版檔繼續。
- 遊戲資料放在程式目錄外。Windows 與 Linux 安裝 ID 各自管理，不自動跨機同步。

## 格式與檢查

第一版的 `session` 是單一 JSON 物件。第二版改用 `sections`，分為 `world`、`actors`、`quest`、`overrides` 和 `simulation`。後者保存其餘遊戲狀態及選用模組資料。保留原有遊戲狀態版本和回放格式。檔案的 `sha256` 依各版本分別涵蓋標準化的 session 或 sections。

遷移時會先驗證來源摘要、玩家與駕駛和保險絲持有人、任務狀態及獎勵、角色位置和檢查點。含自訂內容時，依保存的節點、網格及父子矩陣重新計算門的位置及碰撞尺寸，比對儲存的綁定。寫出前再次解碼第二版，核對可完全重建來源遊戲狀態。缺少來源引用或內容矛盾會中止處理。最後在目的檔鎖內原子寫入。此功能只涵蓋海島單機存檔，不處理伺服器的權威狀態或其他遊戲的私有資料格式。

## 重現

使用自行建置的可信前後版索引。舊版可用 `.runtime/m20/graphics/packages/index.json`，新版須含第二版玩家。下例的 `--door-edit` 指向 Windows 編輯器測試取得的實際編譯清單和資料塊。腳本依摘要取回移動後的門，並在獨立臨時目錄安裝兩版，不觸碰使用中的安裝。Linux 可用 `python3` 執行相同腳本，輸出路徑另取新名稱。

```powershell
python scripts/m20_install_check.py --pair .runtime/m20/graphics/packages/index.json .runtime/m20/save/packages/index.json --product player --door-edit .runtime/m20/graphics/door-edit --report .runtime/m20/save/new-check.json
```

建置會在原生輸出根寫出 `b3d-save-format.txt`。使用 `scripts/m20_refresh.py` 會一併收集。手工整理產品輸入時要連同玩家執行檔複製該標記，沒有此標記的舊版視為第一版。發行計畫會鎖定標記摘要，拒絕將不同存檔版本的玩家混成一組。

## 升級到 beacon

此輪使用 beacon 內附的正式安裝器。發行識別碼為 `17b4d51a1b7a5f2178ea390d7e80e369f1bf8f33bd3a8f33aae17f1ca42219b3`。安裝前比對兩份完整索引、封裝檔、清單與安裝器摘要。各報告的 `installer_source` 為 `new`，`capabilities.test_build` 為 `false`。以下路徑相對於 `.runtime/m20/beacon/`。

| 升級來源 | Windows 與 WSL Ubuntu 各自的結果 | 報告 |
|---|---|---|
| graphics 第一版玩家進度 | 各 19 次安裝操作與 11 次玩家啟動通過。將第 300 步的舊檔轉換成第二版副本。舊版拒讀第二版，仍可開啟原檔。 | `install-player-win.json`、`install-player-linux.json` |
| 緊鄰前版 harbor 第二版玩家進度 | 各 19 次安裝操作與 6 次玩家啟動通過。複製第 300 步的進度，核對副本與原檔位元相同，直接續玩。回退至 harbor 後，舊版可以分別載入原始進度及 beacon 完成的進度。 | `install-previous-player-win.json`、`install-previous-player-linux.json` |
| graphics 獨立編輯器 | 各 19 次安裝操作通過。可更新、回退及移除，保留外部測試資料。未測編輯器專案格式轉換。 | `install-editor-win.json`、`install-editor-linux.json` |

四組玩家均在預設路線續玩至第 5,207 步，另存並重開新版進度。回退與移除新版後，舊版各從原檔通關。兩份進度的檔案摘要在回退及移除前後均未改變。欄位 `migration` 或 `same_format` 記錄原件與副本對照，`save_digests` 記錄保留的兩份進度，`endpoints` 逐項記錄通關狀態。安裝中斷與移除復原另見 [故障驗收](M20_FAULT.md)。

### beacon 雙向重播

取用 Windows 玩家 `2d2c9cd19a0c`、Linux 玩家 `2da6f0b1cb03`。每條路線皆由兩端各自通關，再交換完整輸入紀錄重播。四次執行均成功，各路線內每一步的動作、事件和狀態摘要一致。

| 報告 | 路線 | 返港狀態 SHA-256 |
|---|---|---|
| `cross-builtin/report.json` | 預設塔門，執行 5,207 步 | `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5` |
| `cross-edited/report.json` | X 606 公尺塔門，從第一版第 300 步再執行 4,905 步 | `9004001d66ed432c0ae405eb948d4cb8ebb027a50781b77799a19351bc6c29d1` |

### 重現 beacon 驗收

在 Windows 從專案根執行。測試編輯器時將 graphics 命令中的 `--product player` 改為 `--product editor`。安裝腳本在 WSL Ubuntu 使用 `python3` 和不同報告檔名。每次重跑請另選輸出位置。

```powershell
$root = '.runtime/m20'
$beacon = '66476a6d812d07330b468ee139bcda7fc42a7f78bd45df931c1598a9580836ec'
$graphics = 'e45935761d59e85402832d5f252f8f47995887fa6fdf83f8734e7f8e4972f812'
$harbor = '91d0c72e940cf50c739692a395f331d0efc75ccbdfa43115b4f70c9135977512'
python scripts/m20_install_check.py --pair "$root/graphics/packages/index.json" "$root/beacon/packages/index.json" --index-sha256 $graphics $beacon --use-new-installer --product player --report "$root/beacon/repeat-graphics-win.json"
python scripts/m20_install_check.py --pair "$root/harbor/packages/index.json" "$root/beacon/packages/index.json" --index-sha256 $harbor $beacon --use-new-installer --product player --report "$root/beacon/repeat-harbor-win.json"
$win = "$root/beacon/離線 測試/windows-x64/player/b3d-player.exe"
$linux = "$root/beacon/離線 測試/linux-x64/player/b3d-player"
python scripts/m20_save_replay.py --windows $win --linux $linux --builtin --output "$root/beacon/repeat-builtin"
python scripts/m20_save_replay.py --windows $win --linux $linux --output "$root/beacon/repeat-edited"
```

## graphics 升級到 harbor

本次從 `.runtime/m20/graphics/packages/index.json` 安裝舊版，再用 `.runtime/m20/harbor/packages/index.json` 升級。harbor 的發行識別碼為 `67d3b968251a10c039ebb407f85ecbd0d29270eb4907ca7b30c00c7b133d90b9`。以下報告均位於 `.runtime/m20/harbor/`。

Windows x64 與 WSL Ubuntu x64 玩家各完成 19 次安裝操作和 11 次啟動。舊版在預設塔門路線的第 300 步存檔，新版驗證玩家、任務與完整狀態，另存為第二版副本。從副本續玩至第 5,207 步，存檔後重開成功。切回舊版後拒讀新版檔，原檔仍可通關。移除新版後兩份進度均保留，舊版可再次通關。報告中的 `endpoints` 確認升級、回退及移除後各次返港狀態與下表預設路線完全一致。

| 報告 | 第 300 步原檔 SHA-256 前綴 | 轉換副本 | 第 5,207 步新檔 |
|---|---|---|---|
| `install-player-win.json` | `fe50c6aed1f3` | `dc88a114ed68` | `b17896fbf758` |
| `install-player-linux.json` | `4b867d21c335` | `d67993c32601` | `ce01add1f33a` |

Windows 和 Linux 編輯器各通過 19 次安裝操作，涵蓋升級、回退、移除及保留外部測試資料。編輯器沒有玩家存檔格式，本項未測專案格式轉換。Linux 報告為 `install-editor-linux.json`。Windows 首次安裝 graphics 編輯器超過原先 75 秒上限，未完成的報告保留於 `install-editor-win.json`。僅將每次安裝指令等待時間調為 240 秒，重新測試通過，見 `install-editor-win-240.json`。

原始碼 `scripts/m20_install_check.py` 現已對 Windows x64 的 `editor` 自動使用 240 秒上限，其餘平台或產品仍為 75 秒。可直接執行原腳本，後續報告的 `install_timeout_seconds` 會列出該次上限。此調整未改動任何驗收判定。

### harbor 玩家雙向重播

從解壓包直接取出 Windows 玩家 `84f509d441d6` 和 Linux 玩家 `ae9da381a2fb`。每條路線由兩端各自通關，再交換輸入紀錄。四次執行的返港狀態在各自路線內一致，逐步比對動作、事件及遊戲狀態摘要均相符。這項測試涵蓋同版玩家在無視窗模式的重播，不保證不同版本的歷史回放相容。

| 報告 | 路線 | 返港狀態 SHA-256 |
|---|---|---|
| `cross-builtin/report.json` | 預設塔門，從第 0 步開始，執行 5,207 步 | `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5` |
| `cross-edited/report.json` | 塔門移至 X 606 公尺，從第一版存檔第 300 步再執行 4,905 步 | `9004001d66ed432c0ae405eb948d4cb8ebb027a50781b77799a19351bc6c29d1` |

使用以下命令重跑。安裝測試可將產品換成 `editor`，WSL 使用 `python3`。重播測試從 Windows 啟動，第二條路線使用 `.runtime/m20/save/compare/v1`。每次重跑請另選輸出位置。

```powershell
python scripts/m20_install_check.py --pair .runtime/m20/graphics/packages/index.json .runtime/m20/harbor/packages/index.json --product player --report .runtime/m20/harbor/repeat-player-win.json
$win = '.runtime/m20/harbor/離線 測試/windows-x64/player/b3d-player.exe'
$linux = '.runtime/m20/harbor/離線 測試/linux-x64/player/b3d-player'
python scripts/m20_save_replay.py --windows $win --linux $linux --builtin --output .runtime/m20/harbor/repeat-builtin
python scripts/m20_save_replay.py --windows $win --linux $linux --output .runtime/m20/harbor/repeat-edited
```

## graphics 升級到 walk

玩家實測從 `.runtime/m20/graphics/packages/index.json` 升級到 `.runtime/m20/walk/packages/index.json`。後者的發行識別碼為 `e02a30329e931b999d2fce53f62541a69153c4e736d8bd0b453cf201a3bd8f1e`。本次使用預設塔門。下方的 native 與更早測試保留原始判定，便於追查修正過程。

Windows x64 和 WSL Ubuntu x64 玩家各通過 19 次安裝操作及 11 次玩家啟動。兩端均從舊玩家第 300 步的 `equipped` 進度遷移到 `island.save.2`，驗證世界 `island`、玩家 `p1`、駕駛、保險絲持有人和完整狀態。無效駕駛、矛盾任務與覆寫原檔均遭拒絕。新版從轉換副本續玩至第 5,207 步，另存並重開進度。回退後舊版拒讀第二版，但以舊檔可以通關。移除新版後舊版仍能通關，兩份進度的檔案摘要均未改變。兩端升級後、回退後、移除後的返港摘要完全相同。

| 報告（位於 `.runtime/m20/walk/`） | 第 300 步原檔 | 第 300 步副本 | 第 5,207 步新檔 |
|---|---|---|---|
| `install-player-win.json` | `be19552d0bc1` | `cbe57bc1c8d6` | `454e48cec1e6` |
| `install-player-linux.json` | `8f1d3d6bb42d` | `eea3990892db` | `1d3b3fd3f82c` |

以上為 SHA-256 前綴。完整對照見各報告的 `migration`、`save_digests` 與 `endpoints`。

兩平台編輯器各通過 19 次安裝操作，含升級、回退、移除和外部測試資料保留。編輯器本身沒有玩家存檔格式，未測專案格式遷移。Linux 報告為 `install-editor-linux.json`。Windows 首次安裝 graphics 時超過單次 75 秒的等待上限，`install-editor-win.json` 保留未完成紀錄。使用同目錄 `install-check-240.py` 只延長安裝指令的等待上限至 240 秒，原有判定條件均通過，結果見 `install-editor-win-240.json`。

### 同版玩家雙向重播

兩份報告的玩家執行檔 SHA-256 都與 walk 封裝一致，Windows 前綴為 `944258fc7cc6`、Linux 為 `b68dbdfb1863`。兩端各自通關，隨後交換輸入紀錄，在另一平台重播。兩條路線均通過逐步動作、事件及狀態摘要比對，各路線的四次返港結果相同。

| 報告（位於 `.runtime/m20/`） | 路線 | 返港狀態 SHA-256 |
|---|---|---|
| `walk-default/report.json` | 預設塔門，從頭執行 5,207 步 | `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5` |
| `walk-edited/report.json` | 塔門移至 X 606 公尺，從舊存檔第 300 步再執行 4,905 步 | `9004001d66ed432c0ae405eb948d4cb8ebb027a50781b77799a19351bc6c29d1` |

這兩份報告驗證同版雙向重播。先前版本錄製的回放可能因步行方向及步速計算變更而失配，請保留錄製時使用的玩家。重現本次安裝測試可使用下列命令。更換平台或產品時請另選報告檔名。

```powershell
python scripts/m20_install_check.py --pair .runtime/m20/graphics/packages/index.json .runtime/m20/walk/packages/index.json --product player --report .runtime/m20/walk/repeat-player-win.json
```

## 早期移門存檔專測

舊版採用 `.runtime/m20/graphics/packages/` 的第一版玩家，發行識別碼開頭為 `4611d0e3`。新版由 `scripts/m20_refresh.py` 和 `scripts/m20_candidate.py --products player` 產生，位於 `.runtime/m20/save/packages/`，識別碼為 `b241ea7929c972319921108597a85e8b17481cc1082b02c4956de37c33f91a8d`。這組兩包僅測試本機存檔，使用軟體繪圖版的無視窗模式，未簽核或對外發布。舊版八包原樣保留。

Windows x64 與 WSL Ubuntu x64 各通過 19 次安裝操作和 12 次玩家啟動。報告在 `.runtime/m20/save/install-win.json`、`.runtime/m20/save/install-linux.json`。其中 `commands` 記錄切版、回退、檔案核對及移除，`game` 記錄啟動參數、執行檔摘要和實際結果，`migration` 及 `save_digests` 可比對下表的 SHA-256 前綴。

| 平台 | 第 300 步原檔 | 第 300 步轉換副本 | 第 5,205 步新進度 | 返港狀態 |
|---|---|---|---|---|
| Windows | `a7128fbbefe1` | `aaa25c5e8a6c` | `c569f43b03b8` | `5991d8e65e70` |
| Linux | `25262a34fda6` | `bfc2f41a90aa` | `8fbf5d4d38b2` | `9004001d66ed` |

舊版在 `tick_budget` 用盡時存下 `equipped` 進度。轉換後完整還原所有狀態，包括世界 `island`、駕駛與保險絲持有者 `p1`、塔門 `tower_door` 的 X 座標 606 公尺。另用摘要正確但分別含有無效駕駛、矛盾任務和錯位塔門的三個舊檔驗證，皆回覆 `INTEGRITY_ERROR`，未產生副本。同檔轉換或覆蓋已存在的目的檔也被拒絕。

新版從副本推進到 `completed` 並重開。切回舊版後，舊版拒讀新版進度，讀取第一版原檔可以通關。移除新版後再用舊版通關，兩份進度摘要仍不變。同平台各次返港摘要一致，兩平台之間摘要不同。本次未驗證跨平台位元一致性、共用塊回收或伺服器移交。

## 塔門移位後的雙向重播

上表的跨平台差異可用同一份第一版存檔重現。原本未移門的路線在第 2,566 步進門，兩平台記錄速度均為 4 公尺／秒。將門移至 X 606 公尺後，第 2,547 步的水平速度向量在兩端都是 `[3.9631823462359366, -0.5414662413150201]`，但 `std::hypot` 在 Windows 得到 `3.9999999999999996`，Linux 得到 `4.0`。第 2,564 步進門時保存了這個速度差，導致返港摘要不同。對照資料位於 `.runtime/m20/save/compare/`。

主線在 `game/play/quest.cpp` 以固定順序計算平面向量長度。測試使用上方專測包與修正後的兩個主線執行檔，分別從 `.runtime/m20/save/compare/v1` 的第 300 步繼續，兩平台自主玩到第 5,205 步，再交換兩份完整紀錄重播。存檔本身未改寫，SHA-256 為 `9dcaecaab6735903204a514374ee022ccbf0ae656df3329cec6ea56b1adf1f6c`。

| 本機報告（相對於 `.runtime/m20/save/`） | 結果 |
|---|---|
| `trace-before/report.json` | 修正前兩個方向均於第 2,547 步回覆 `REPLAY_DIVERGED`。兩端自主完成後的存檔排除執行個體 ID，僅任務里程碑不同。 |
| `trace-after/report.json` | 修正後 Windows `d6626194c6d9`、Linux `cd9fd642e52a` 共 4,905 步的動作、事件與狀態摘要逐步相符。兩份新存檔的狀態排除執行個體 ID 後相同。雙向重播皆成功，四次返港摘要均為 `5991d8e65e709807827da99fdbae9cfb51e2bdce4a529e1cdf5f6fdc2cc8fffa`。 |
| `trace-after/pre-linux-to-post-win.json` | 修正前 Linux 已錄製的移門回放在新版 Windows 仍於第 2,547 步失配。請保留錄製時的玩家版本，或從進門前的相容存檔重新錄製。 |

在 Windows 使用 WSL Ubuntu 重跑，輸出需選用尚不存在的目錄。第一個命令預期以狀態碼 1 結束，第二個命令預期為 0。可用 `--save` 指定另一份同場景的第一版第 300 步存檔。

```powershell
python scripts/m20_save_replay.py --windows '.runtime/m20/save/離線 測試/windows-x64/player/b3d-player.exe' --linux '.runtime/m20/save/離線 測試/linux-x64/player/b3d-player' --output .runtime/m20/save/before-repeat
python scripts/m20_save_replay.py --windows .runtime/game/build/b3d-island.exe --linux .runtime/m20/vulkan-linux/b3d-island --output .runtime/m20/save/after-repeat
```

這項測試只驗證指定路線、兩組執行檔及無視窗模式。雙向成功代表此次主線玩家可重播彼此的紀錄，不保證歷史回放或其他路線均能跨版使用。

## graphics 升級到 native 的預設路線

從 `.runtime/m20/graphics/packages/index.json` 升級至 `.runtime/m20/native/packages/index.json`，後者發行識別碼為 `79ce6d2db8ebe6bf1a1014bea32da55d8ad5690040425a90314e100a0670912f`。這次測試保留預設塔門，未使用編輯器移動過的資產。以下報告均位於 `.runtime/m20/native/`。

| 產品 | 報告 | 判定 |
|---|---|---|
| Windows、Linux 編輯器 | `install-editor-win.json`、`install-editor-linux.json` | 各 19 次安裝操作通過，含升級、回退與移除。編輯器無玩家存檔格式，僅以外部測試資料檢查隔離，未測專案格式轉換。 |
| Windows 玩家 | `install-player-win.json` | 19 次安裝操作、11 次玩家啟動通過。新舊版及移除新版後的返港摘要皆為 `50d575e95345` 開頭。 |
| Linux 玩家 | `install-player-linux.json`、`install-player-linux-removal.json` | **未通過**。首測在回退後發現返港摘要不同。重測把同一個精確比較留到移除後執行，完成 19 次安裝操作及 11 次玩家啟動，舊版兩度為 `50d575e95345`，新版為 `d8912d9f4c69`。 |

兩平台均從第 300 步的第一版進度遷移，核對玩家及駕駛、保險絲持有人和所有狀態後，以第二版副本前進至第 5,207 步並重開。回退時舊版拒讀第二版，但可讀第一版。移除新版後舊版可再通關。兩份進度都未被移除或改寫。Windows 原檔、轉換副本、通關存檔摘要前綴依序為 `ac593b7413b1`、`172e8aefbf52`、`204863ab693b`，Linux 重測依序為 `c9dcee6c5e37`、`ca0d02aeb89f`、`88bc01d07539`。

另從第 0 步直接進入預設路線，排除存檔遷移影響。`route-diff.json` 顯示 5,207 步的 AI 動作與事件一致。第 2,509 步的導航角度出現尾數差。第 2,535 步的 `route-win/s2535` 和 `route-linux/s2535` 顯示水平速度 X 分量分別為 `3.9667981495360363` 和 `3.966798149536036`，速度為 `4.0` 和 `3.9999999999999996`。第 2,566 步入塔時記錄了這項速度差。`cross-builtin/report.json` 確認兩個方向的重播均在第 2,535 步失敗，兩端的最終遊戲狀態排除執行個體 ID 後只有里程碑不同。

可將下列命令中的產品換成 `editor`，由 WSL Ubuntu 執行時使用 `python3`。每次請另選報告檔名。雙向重播命令從 Windows 執行。

```powershell
python scripts/m20_install_check.py --pair .runtime/m20/graphics/packages/index.json .runtime/m20/native/packages/index.json --product player --report .runtime/m20/native/repeat-player-win.json
python scripts/m20_save_replay.py --windows '.runtime/m20/native/離線 測試/windows-x64/player/b3d-player.exe' --linux '.runtime/m20/native/離線 測試/linux-x64/player/b3d-player' --builtin --output .runtime/m20/native/repeat-builtin
```
