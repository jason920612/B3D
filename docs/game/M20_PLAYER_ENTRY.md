# M20 玩家多世界入口

新建置的原生玩家能從自己的發行目錄讀取 `manifest.json`。工作目錄可以不同。多世界發行仍需透過 `game.release.plan` 指定集合內的 `entry_world_id`，例如同時封裝已用 `release=true` 編譯的路燈 `lamp`、塔門 `gate` 和內嵌 `coast`，預設選擇 `lamp`。

## 使用方式

以下以 Linux 為例，Windows 請用 `.\b3d-player.exe`。

```bash
./b3d-player --list-worlds --json
./b3d-player
./b3d-player --world gate
./b3d-player --world coast --headless --json
./b3d-player --content /path/to/scene.json
```

| 來源 | 行為 |
| --- | --- |
| 有發行清單，未指定其他來源 | 選擇 `entry_world_id` |
| `--world <ID>` | 按原始 UTF-8 世界識別碼選擇包內內容 |
| `--content <JSON>` | 直接使用指定內容檔，略過預設入口 |
| `--load`、`--replay`、工作空間 `--root` 加 `--instance` | 依其保存的狀態讀取，不以新入口重設 |
| 無發行清單的獨立開發程式 | 未指定內容時使用內建海島 |

`--world` 不可再搭配其他內容來源。列舉命令只讀取目錄資訊，選用後才讀取該世界的場景位元組。未知世界回報 `NOT_FOUND`。入口不在集合、非本平台玩家、檔案或世界識別錯配等情況回報 `INTEGRITY_ERROR`。外部 `--content` 由呼叫者選擇，沒有包內摘要保證。

## 內容與玩法

`gameplay_world_id` 為 `island`，沿用 `island.relight` 的角色、任務和模擬。包內 `content_world_id` 決定載入哪一份 M8 靜態場景。該場景覆疊於海島，沿用既有的材質、節點位置、點光源和 `tower_door`、`warehouse_door` 互動門碰撞綁定。選擇不同場景不會產生新任務或替換網路伺服器世界。輸出另列 `content_source`、`world_revision`，有作者內容時列出 `content_sha256` 及 `authored_lights`。

M8 世界的 F5、F9 預設存檔位置按世界 ID 分開。若指定 `--save`，已有另一世界的存檔會收到 `REVISION_CONFLICT`。存檔與回放包含選定的內容副本，讀回不依賴後續重新打包的入口。單一內嵌海岸沿用舊存檔與回放格式。

## 驗證與相容性

包內檔名固定為 `worlds/<SHA-256(UTF-8 ID)>.json`。每筆作者世界對應一筆 `asset_sources` 及 `files` 紀錄。啟動時比對玩家本體、所選內容檔的長度和 SHA-256。新包在內容中加入 `_b3d_world`，紀錄 ID 與 M8 編譯版本，在發行清單的世界項目記錄 `content_sha256`。舊版內容沒有這些欄位，仍可按既有檔名、清單和檔案摘要讀取。啟動時的檢查用於偵測不一致，安裝前仍需從可信紀錄核對整體發行包。

用同版原生玩家、`b3d-client` 和 `b3d-install` 準備本機建置輸入目錄，保留 `b3d-island` 玩家建置名稱、後端清單、必要著色器及存檔版本標記。在專案根目錄執行以下指令，指定全新的測試目錄。

```bash
python -B scripts/check_m20_entry.py --build <player-build> --work <fresh-output>
```

檢查會實際匯入兩份 glTF、編譯 M8 release 內容、執行 M20 計畫與封裝，再從無關目錄啟動玩家。驗收包含預設路燈、切換塔門、存檔、回放、內嵌海岸、獨立模式、顯式外部內容、舊版清單及錯配拒絕。檢查結束時比對原資產、檔案包、程式目錄及存檔。這是無視窗驗收，沒有量測 GPU 呈現。

## 隔離驗收結果

[實測紀錄](M20_PLAYER_ENTRY.json) 保存兩端獨立測試及一次跨平台封裝的摘要。測試只為新產生的兩個 glTF 幾何宣告本機測試授權，使用新編譯的純軟體玩家，另從已核對的 Headland 本機包取得 `b3d-client` 與 `b3d-install` 作為封裝相依。未執行安裝或網路測試。

Windows x64 與 Linux x86-64 各自匯入、編譯及封裝後，預設入口均為一盞作者點光源，塔門場景有 `tower_door` 互動綁定，存檔與回放保留塔門選擇。每端 13 項錯配或衝突均被拒絕。獨立工作空間產生的編譯版本各自鎖定，不能據此推斷兩個獨立發行包完全一致。

在同一工作空間以一次發行計畫同時指定兩平台，將相同兩份 M8 版本放進兩個玩家包。兩端分別執行預設入口、`--world gate` 與 `--world coast`，六局均在 5,207 tick 完成。每個選項的 Windows 與 Linux 內容摘要、版本、最終模擬摘要相同。

## 合併物理與音訊後的雙平台驗收

[整合結果](M20_PLAYER_ENTRY_717CEED.json)使用 `717ceed` 的 514 項輸入。兩端重建玩家、安裝器和連線客戶端，網路識別碼均以 `1a57deb9` 開頭。只封裝玩家，沒有變更 Headland 離線包或發行通道。每包的 61 個清單成員均已核對。

| 選項 | 入口 | 每端步數 |
|---|---|---:|
| 預設 | `lamp` 路燈 | 5,207 |
| `--world gate` | 塔門 | 5,207 |
| `--world coast` | 內嵌海岸 | 5,207 |
| `--world coast --dock` | 雨天碼頭 | 5,602 |

各平台合計 21,223 步。按步序比對遊戲摘要、最終狀態和 48 kHz 無裝置音訊的取樣計數，四條路線皆相同。兩端另各通過 13 項負例。另用原生宿主驗證三體接觸的 `block.ldlt.1`，玩家路線仍採預設解算器。本輪只驗收無視窗模式，尚未驗證實際裝置的影像及聲音。

本機測試目錄為 `dist/B3D-M20-entry-test-717ceed`。索引 SHA-256 為 `96b78f810641df702604bcf4e58945fe27808cc3fb242b6475152602da5682e3`。Windows 已解壓到 `windows` 子目錄，可在該目錄執行 `.\b3d-player.exe --list-worlds --json`。
