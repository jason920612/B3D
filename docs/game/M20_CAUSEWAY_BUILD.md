# Causeway 本機建置與三世界封裝

Causeway 以 [Headland](M20_HEADLAND_BUILD.md) 為前版。Windows 和 Ubuntu WSL 各自建置玩家、編輯器、專服與 SDK。這份流程只建立本機候選，沒有簽章或公開發布步驟。

## 本機結果

本輪通過[物理、駕駛權與光照預檢](M20_CAUSEWAY_PREFLIGHT.json)、[三世界內容核對](M20_CAUSEWAY_M8.json)及[非圖形整合驗收](M20_CAUSEWAY_INTEGRATION.json)。原包與驗收原始記錄在 `.runtime/m20/causeway/`。兩平台位於同一台機器。以下識別值只適用於首輪候選。

| 項目 | 識別值 |
|---|---|
| 發行 ID | `b9b07bbf5993c8562b40c2c5a974555465e613c74bce363b15516a448e8e4df1` |
| `packages/index.json` SHA-256 | `551a545ae567ecd5b21db672d2e95d3fa7d2b63ab61e8215816ae3d4b93bb727` |
| `seawall.json` SHA-256 | `ba38c16dc9260f243b16bee42f36b546de3ac492721ef81af0b1a7a81fcd31a3` |
| `causeway-worlds.json` SHA-256 | `447832b0e5a681732e0e256402a41b279edc51cf10440d0006681f5d4f8b20a7` |
| `rebuilt.json` SHA-256 | `1bf3b37b8ec80a9a7498a4bc5eaa8b4272706a94c9dfe53b639fb661ac54aa9f` |
| `integration.json` SHA-256 | `443c8795cf1a29e800f19a7fc1bd099df7bb17ca4d399ff0f1459ef0b3820945` |

兩平台的碰撞能量、座位競爭及駕駛權轉移都通過。Windows 的 GeForce RTX 4060 通過 D3D12 光度、材質與陰影校正，包含 718,848 筆有效級聯樣本和 8,445 個變動像素。Linux 通過 CPU 校正，明確拒絕 D3D12 請求。

Windows 通過 21 項產品命令，Linux 通過 23 項，兩端各通過九項 SDK 命令。兩平台的預設海岸任務都在第 5,207 步返港，終態與回放、讀檔續玩、同版封裝前驗收及 Headland 相同。編輯器使用 7、11、19 三個種子試玩兩個世界，六條軌跡逐一跨平台相同。八包各自從相同產品檔案重封兩次，位元組皆與原包一致。

四組玩家與專服配對均成功連線。兩平台原封編輯器啟動的專服都為玩家與觀眾推送第 1、2、3 步，每個角色的最終摘要與專服及重新同步結果一致。預設世界的六欄交握中，只有 `simulation_digest` 改為 `7a60580bd4bbdb18f1d976d36cb9557a0230027acc072f683a010536fb4f1dac`。請同步升級玩家與專服。

Windows 首次驗收時，負責檢查專服相依項的程序找不到 `dumpbin`。載入 MSVC 環境後，分別執行 `headless`、`trial`、`stream` 和 `sdk`，全部通過。檔案與原包均未替換，保留首次錯誤記錄於 `.runtime/m20/causeway-build/logs/windows-check_m20_headless-1798563965757295500.err`。

## 快照與比對

本輪自 `cce8f66b5028e447e97b3dc8408c348263bcb58b` 建立快照。以 `git archive` 讀取該次提交，各自計算 Git 內容與快照檔案的 SHA-256。525 份輸入逐檔相同，`game/` 和 `b3d/` 都沒有遺漏或額外檔案。本機清單保存在 `.runtime/m20/causeway-build/git-inputs.json`，`snapshot.json` 的 SHA-256 為 `7aea9dbb596a83e561e31ef4b06d992deb8b970158503e2707c25e1fcf03a66f`。地圖生成器從快照重算的 77 個節點通過比對。

完整檔案清單見[來源快照](M20_CAUSEWAY_SOURCE.json)。Windows 的 15 份原生檔案通過可攜路徑驗收。與 Headland 相比，每平台的編輯器、玩家、專服分別有 14、6、2 個產品檔變動。SDK 產品檔沒有變動。

## 入口與內容

操作方式及場景說明見[海岸、倉庫燈籠與塔門](M20_CAUSEWAY_WORLDS.md)。

預設入口 `coast` 使用內建海島地圖。玩家可用 `b3d-player --list-worlds` 列出世界，以 `--world lamp` 或 `--world gate` 選擇其他佈景。三者沿用海島任務。兩平台玩家包與編輯器包各攜帶兩份 M8 場景，檔名採用 `worlds/<世界識別字的 SHA-256>.json`。專服與 SDK 只記錄發行組的世界版本，不攜帶場景檔。

所有產品沿用同一份來源快照。快照除鎖定 Headland 的地圖生成器及其原始輸入，還包含 [Causeway 配方](../../examples/game/causeway.json)和 [M8 建置工具](../../scripts/m20_causeway_worlds.py)。每次封裝在新工作區產生世界，以 `release` 模式編譯，並從快照再次計算兩個非內建世界的版本及內容摘要。M8 來源紀錄包含絕對路徑。獨立重建需在同一部 Windows 主機、同一個 `TEMP` 下進行，且兩次烘焙不能重疊。工具遇到已存在的同名暫存目錄會停止，不復用其中的資料。

玩家包的 `b3d-client` 用來連線，編輯器隨附與同平台專服包一致的 `b3d-server`。SDK 不含這兩個程式。編輯器串流驗收見 [M20 編輯器串流](M20_EDITOR_STREAM.md)。

## 版本與通道

Headland 的單世界集合和 Causeway 的三世界集合各自維護預覽通道。新通道的前進與回退只在三世界版本之間進行。跨版本更新與還原使用本機原生安裝器的產品路徑，保留前版安裝與玩家存檔副本。驗收程式會檢查舊集合不能用作新集合的通道回退目標。

## 本機重建

依 [Headland 的工具鏈說明](M20_HEADLAND_BUILD.md)準備 Windows MSVC 環境與 Ubuntu WSL。保留前版 `.runtime/m20/headland/packages/`、`.runtime/m20/headland-input/` 及[整合摘要](M20_HEADLAND_INTEGRATION.json)。從專案根目錄執行下列命令，每次使用全新的候選名稱。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'causeway2'
$tool = 'scripts/m20_tide.py'
$build = ".runtime/m20/$name-build"
python -B $tool capture --name $name --profile breakwater --previous headland
if ($LASTEXITCODE) { throw 'capture' }
foreach ($step in 'editor','server','network','support') {
    python -B $tool $step --name $name --jobs 2
    if ($LASTEXITCODE) { throw "Windows $step" }
    wsl -d Ubuntu --exec python3 -B $tool $step --name $name --jobs 2
    if ($LASTEXITCODE) { throw "Linux $step" }
}
python -B scripts/m20_seawall.py $build
if ($LASTEXITCODE) { throw 'Windows preflight' }
wsl -d Ubuntu --exec python3 -B scripts/m20_seawall.py $build
if ($LASTEXITCODE) { throw 'Linux preflight' }
python -B scripts/m20_seawall.py $build --verify
if ($LASTEXITCODE) { throw 'compatibility' }
foreach ($step in 'pack','probe','cross','archive') {
    python -B $tool $step --name $name
    if ($LASTEXITCODE) { throw $step }
}
wsl -d Ubuntu --exec python3 -B $tool probe --name $name
if ($LASTEXITCODE) { throw 'Linux probe' }
python -B scripts/m20_tide_report.py ".runtime/m20/$name" --rebuilt $build --write
```

封裝前的物理、駕駛權與光照檢查仍存放於 `seawall.json`。封裝後的 `causeway-worlds.json` 記錄兩份 M8 內容與發行索引的關係。以相同名稱移除最後一行的 `--write` 可重核既有整合紀錄。
