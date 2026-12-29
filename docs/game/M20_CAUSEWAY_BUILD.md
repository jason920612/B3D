# Causeway 本機建置與三世界封裝

Causeway 以 [Headland](M20_HEADLAND_BUILD.md) 為前版。Windows 和 Ubuntu WSL 各自建置玩家、編輯器、專服與 SDK。這份流程只建立本機候選，沒有簽章或公開發布步驟。

## 入口與內容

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
