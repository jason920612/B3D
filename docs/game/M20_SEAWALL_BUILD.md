# Seawall 本機建置與封裝前檢查

Seawall 以 [Harborlight](M20_HARBORLIGHT_BUILD.md) 為升級基準。兩平台各有玩家、編輯器、專服和 SDK，研究套件另行製作。兩端都保留 `advanced` 與 M11 的 CPU 校正。Windows 使用可攜編譯設定、D3D12 及 DXR。Linux 在 Ubuntu WSL 建置，對指定 D3D12 的請求必須明確回傳 `CAPABILITY_UNAVAILABLE`。

## 本機結果

兩平台八包已通過[封裝前檢查](M20_SEAWALL_PREFLIGHT.json)與[非圖形整合驗收](M20_SEAWALL_INTEGRATION.json)。每項檢查都使用本輪建置的原生程式，核對發行包中對應檔案的 SHA-256。候選及原始證據保存在 `.runtime/m20/seawall/` 與 `.runtime/m20/seawall-build/`。這是 Windows 與同機 WSL 的本機候選，沒有對外發行。

| 資料 | 識別值 |
|---|---|
| 發行 ID | `489a94d4f68161b2955fe2981eb862c316a78bfcdcd47730e653d7ea18f128c5` |
| `packages/index.json` SHA-256 | `d702db2bdd1f473465dfa40c87e0f652d4307464e62eaf9384811cba8fca5923` |
| 499 項輸入的 `snapshot.json` SHA-256 | `ffc1dac9297de1d700707f819e9549012261b255b2958b52eaea4a02a40ba498` |
| `seawall.json` SHA-256 | `87b91641f04dedf26765e99a5df3029dfc3438ca50a40303f1d61233233e129d` |
| `rebuilt.json` SHA-256 | `f862767f1c760b12abb17da1837119e4d64b3f953b1777f9f08401ae58701871` |
| `integration.json` SHA-256 | `12af027fce44885b3b6df32de05ac6578dca01c7db0bf5121f93f820737da9ec` |

兩端斜軸掃掠角度誤差為 0，三體碰撞後總能量 7 J。蓄意引入約 1/3 J 的異常增能時，兩端均回報 `ENERGY_GAIN` 並保留原狀態。顛倒兩名玩家的上車請求次序不影響裁決。落選玩家重試時，原駕駛、車速及姿態均不變。駕駛重試、離開或轉移世界後，座位都可重新取得。

兩端各通過五項 CPU 光照校正。Windows 的 GeForce RTX 4060 另通過 D3D12 光度、材質及陰影測試，包含 718,848 筆有效級聯樣本和 8,445 個移動像素。Linux 實測拒絕 D3D12 光度與陰影請求。

Windows 21 項、Linux 23 項產品命令和各九項 SDK 命令通過。兩平台燈塔任務都在第 5,207 步返港，終態與回放及讀檔續玩相符。編輯器測試採用 7、11、19 三個種子，harbor 在 5,200、5,209、5,206 步完成，orchard 在 5,263、5,257、5,270 步完成，六條位置軌跡跨平台一致。雙城與四組玩家、專服配對均成功。八包各自從相同產品檔案重封的內容一致。另見[獨立重編](M20_SEAWALL_REBUILD.md)。

與 Harborlight 相比，每平台的編輯器、玩家和專服分別有 4、3、2 個產品檔異動，兩平台 SDK 和安裝器內容都不變。僅網路交握的 `simulation_digest` 改為 `f7b6b483122920fbe4dd60654551e301d15ddb803b2405e1b3aff4c6601dac57`。請同步升級專服和玩家。另見[存檔升級與還原](M20_SEAWALL_UPDATE.md)。

## 相容條件

- [封裝前檢查](../../scripts/m20_seawall.py)直接呼叫新建置的四個原生程式。M9 檢查斜軸旋轉掃掠、三體能量及異常增能時的狀態回復。M10 以兩個玩家競逐一個座位，另驗證落選者重試、駕駛重試、離開及跨世界移交。M11 在兩端檢查五項 CPU 校正，另在 Windows 以實體 D3D12 執行光度、材質與陰影驗收。
- 新版兩端須有相同的交握資料及燈塔終態。與前版比對時只允許模擬摘要變更，既有存檔與重播的格式名稱必須相同。格式相同仍須獨立測試升級和還原。不要混用兩版玩家與專服。
- 建置目錄保存 `gate-windows/`、`gate-linux-native/`、`seawall.json` 及 `snapshot.json`。另以 `rebuilt.json` 及各產品清單比對封裝內的實際程式。重建比對副本只用於檔案比較，完整候選須通過兩端檢查與整合摘要。

首輪 Linux 直接使用掛載的 Windows 目錄，因無法保證鎖檔僅供目前使用者存取，在第一步收到 `PERMISSION_DENIED`。拒絕紀錄保留在 `gate-linux/`。正式流程改用 WSL 原生私有暫存目錄執行，產物維持原建置位置，完成後另存報告。未放寬鎖檔權限檢查。

## 操作

從專案根目錄使用新名稱，保留前版的 `.runtime/m20/harborlight/packages/`、`.runtime/m20/harborlight-input/` 及[整合摘要](M20_HARBORLIGHT_INTEGRATION.json)。下列指令採序列執行。兩端可以並行，同一端的 `network` 需要等 `server` 完成。執行 Windows 檢查時須有支援 D3D12 的硬體及除錯層。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'seawall2'
$tool = 'scripts/m20_tide.py'
$build = ".runtime/m20/$name-build"
python -B $tool capture --name $name --profile breakwater --previous harborlight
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

重驗既有成果可執行 `--verify` 及最後一行，移除 `--write` 並使用對應的候選名稱。檢查會讀取該輪的原始檔案、前版索引及本機報告。
