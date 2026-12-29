# Tide 本機八包整合

本次整合將 Windows 玩家端的 [DXR 日光](M16_PLAYER_DXR.md)、兩平台原生專服與客戶端、[城市分工](M14_INTEGRATION.md)及[燈塔試玩配置](M19_MATRIX.md)放入新的本機候選。前版 `17b4d51a` 及其驗收紀錄保持原樣。這個流程不簽署、不向外部服務發布，也不會切換公開通道。

## 本機結果

本次候選的發行識別碼是 `d3ff537ef259cd61ecab6623c287fc572545f8e863afe1ee6f9af5b98e4e5094`。索引 SHA-256 為 `c43d1da04fef8a678476fc35eb9b67efb9ffa805f0707160346fb0c47e4e8b9a`。[整合驗收摘要](M20_TIDE_INTEGRATION.json)保留八個產品及原始報告摘要。對舊版執行更新另見[玩家進度重開](M20_TIDE_UPDATE.md)。

| 驗收 | 觀察 |
|---|---|
| 封裝 | Windows 21 項、Linux 23 項產品檢查通過。兩次重新封裝的檔案都和原來八包逐位元一致。沿用相同輸入檔，未從零重新編譯第二組。 |
| 玩家 | 雙平台無視窗玩家、逐步動作回放與第 300 步讀檔續玩均在第 5,207 步返港。任務摘要為 `50d575e95345ee91148fd0784c5d633b6674c3dd4f8f2079c33dad846ade17e5`。 |
| 專服 | Windows 與 Linux 玩家和專服四組配對皆通過。兩端各跑兩座萬人城市，每城執行 13 步及 13,000 次移動。角色及事件摘要一致。 |
| SDK | 雙平台各九條指令。擴充模組正常載入。錯誤 ABI 或摘要不符時，原模組仍可執行並保存狀態 44。 |
| 編輯器 | 兩端均從解壓目錄讀取 `sample.gltf`，在新工作空間匯入、查回，範例原檔不變。原生宿主皆執行以下六局。 |

專服握手中的 `simulation_digest` 變成 `5724c883622a4ec3efaec63dff91c10330da76e6797f151dfb48590d3e8d1884`。與前版不同，不能將舊連線直接交給這個版本。部署多人遊戲時請一起更換同版的玩家連線工具和專服。

兩端各六個試玩結果的逐步位置雜湊一一相符。六條軌跡各不相同。下表為 Windows 和 Linux 對應位置的共同摘要前八碼。

| 世界 | 種子 | 返港步數 | 位置 SHA-256 |
|---|---:|---:|---|
| harbor | 7 | 5,200 | `7daa22f8` |
| harbor | 11 | 5,209 | `42dc7947` |
| harbor | 19 | 5,206 | `b723463d` |
| orchard | 7 | 5,263 | `26064e76` |
| orchard | 11 | 5,257 | `4c1dba66` |
| orchard | 19 | 5,270 | `31ba68c4` |

## 可重建的輸入

Windows 使用 MSVC x64、Ninja、Vulkan SDK 的 DXC，啟用 `all`、`B3D_RENDER` 及 `B3D_ADVANCED_DXR`。日光陰影變體內嵌在玩家程式，預設關閉。Linux 使用 Ubuntu x64、Clang、Ninja、OpenSSL、GdkPixbuf、SDL2 與 Vulkan，啟用 assets、physics、play、npc、lighting、trial。Linux 玩家使用 Vulkan 或軟體繪圖，未啟用 DXR。專服及多人客戶端另建 `B3D_SERVER_ONLY=ON`。每個平台都從實際專服取得六欄交握，兩端必須一致。

本次 Windows 連線工具來自 [M15 排程對照](M15_LATENCY.md)的獨立 Release 建置，採用前核對專服來源、執行檔和組態。兩個平台沿用前版 SDK、安裝器和編輯器直譯環境。透過 [m20_refresh.py](../../scripts/m20_refresh.py) 更新原生玩家、編輯器宿主、Python 模組及範例。玩家與編輯器內附的玩家執行檔必須符合相同摘要。SDK 使用外部消費程式重驗，包含錯誤 ABI 與錯誤摘要拒絕。

## 重現流程

從專案根目錄操作，`--name` 指定新的英數名稱。範例假設本機保留 `.runtime/m20/pkg-beacon` 及 `.runtime/m20/beacon/packages/index.json`。另選基線時要在 `pack` 同時傳入對應的 `--previous-input` 和 `--previous-index`。Linux 的 SDL 開發前綴可於 `editor` 傳入 `--sdl-prefix`。先依 [M20 本機建置](M20_LOCAL.md) 準備兩端工具鏈。每步都必須成功才可繼續。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'tide2'
$tool = 'scripts/m20_tide.py'
python -B $tool capture --name $name
python -B $tool editor --name $name
python -B $tool server --name $name
wsl -d Ubuntu --exec python3 -B $tool editor --name $name
wsl -d Ubuntu --exec python3 -B $tool server --name $name
python -B $tool network --name $name
wsl -d Ubuntu --exec python3 -B $tool network --name $name
python -B $tool validate --name $name
python -B $tool pack --name $name
python -B $tool probe --name $name
wsl -d Ubuntu --exec python3 -B $tool probe --name $name
python -B $tool cross --name $name
python -B $tool archive --name $name
python -B $tool dxr --name $name
python -B scripts/m20_tide_report.py ".runtime/m20/$name" --write
```

建置命令預設每組兩個工作。若已具備本機相同來源的 Windows 專服 Release 版，可將 Windows 的 `server` 步驟換成 `adopt --server-source <工作區>`，該工作區需同時保留 `game` 和 `build`。原生來源不符時應從頭建置。`capture` 建立原生與 Python 快照。本次編譯期間，`b3d/game_commands_m14.py` 補上城市排程選項的 CLI 說明。檢視差異後以 `capture_editor --accept-editor game_commands_m14.py` 另存這份編輯器輸入，保留首份快照與新舊摘要，並重新核對原生來源未變。一般重建無需此步驟。

## 證據範圍

原始建置、命令列及輸出在 `.runtime/m20/tide-build/`，封裝輸入在 `.runtime/m20/tide-input/`，發行索引和成果在 `.runtime/m20/tide/`。建置初期使用該工作區旁的 `tide-tools` 隔離輔助程式，後續整理為 [m20_tide.py](../../scripts/m20_tide.py)。[封裝試玩](../../scripts/m20_editor_trial.py)從解壓後的編輯器載入 Python 裁判及原生宿主，各跑兩世界三種子，要求兩種天氣和六條不同位置軌跡。這項驗收只檢查封裝後的實際規則玩家，完整候選與基準配對另見 [M19](M19_MATRIX.md)。

[整合核對工具](../../scripts/m20_tide_report.py)預設重讀本機 `integration.json` 和各項原始證據，首次以 `--write` 建立，不覆寫舊紀錄。此摘要涵蓋玩家存讀、封裝試玩、專服、交叉連線、SDK 和重封。即時光照的像素及硬體判定另由 [M16 玩家測試](../../scripts/m16_player_shadow.py)記錄。Windows 與 WSL 共用主機，無法證明乾淨機器、實體異機網路、指定硬體效能及正式發行資格。
