# Headland 本機建置與編輯器串流

Headland 從 [Seawall](M20_SEAWALL_BUILD.md) 升級。Windows x64 和 Ubuntu WSL x64 都建置玩家、編輯器、專服及 SDK。原包測試使用各平台的獨立程式和全新工作區，不載入開發中的玩家存檔。

## 本機結果

兩平台通過[封裝前檢查](M20_HEADLAND_PREFLIGHT.json)及[非圖形整合驗收](M20_HEADLAND_INTEGRATION.json)。八包、通道清單與執行證據存放在 `.runtime/m20/headland/`，快照及編譯記錄在 `.runtime/m20/headland-build/`。這次在同一部 Windows 主機和 Ubuntu WSL 上驗收，未向外部通道發布。

| 資料 | 識別值 |
|---|---|
| 發行 ID | `9a53572771c1e8e9768a794152fed574702f5ee969bc853613c409c80dc4c660` |
| `packages/index.json` SHA-256 | `8024ea7d66359e2d606abb346c7744a06b837f302ee8e3fb7252478b1bec5975` |
| `snapshot.json` SHA-256 | `3bab511ace476ac98a6e0c895c525f5bfec33696bfdf9219eeb42da0061ca02d` |
| `seawall.json` SHA-256 | `f6f9ef5e9abc7659da60f7de1da8f8df9be21885b481b6778e2c2cb3267d758b` |
| `rebuilt.json` SHA-256 | `a21b3ad03bcd8a4ee81c9b5ac284182b549153000e641d6495407d0128889c49` |
| `integration.json` SHA-256 | `f7d71c775b3a1bd25006b49a9a5aae8c0c3015199d70476c67c396e90ca5b1fa` |

兩平台均通過碰撞能量、駕駛權及 CPU 光照檢查。Windows 的 GeForce RTX 4060 通過 D3D12 光度、材質及陰影測試，包含 718,848 筆有效樣本與 8,445 個變動像素。Linux 明確拒絕 D3D12 請求。Windows 可攜路徑檢查涵蓋 15 份原生檔案。

原封編輯器在兩平台各自啟動隨附的專服。玩家與觀眾均收到第 1、2、3 步，兩個角色各自套用的第 3 步摘要與專服及重新同步的可見狀態一致。同一角色在兩平台的結果相同。雙城驗收與玩家、專服四種平台配對都通過。

Windows 通過 21 項產品命令，Linux 通過 23 項，兩端各通過九項 SDK 命令。燈塔任務在第 5,207 步返港，回放、讀檔續玩與原任務終態相同。以 7、11、19 三個種子進行編輯器試玩，harbor 分別在第 5,200、5,209、5,206 步完成，orchard 在第 5,263、5,257、5,270 步完成。六條軌跡均跨平台一致。

從同一組產品檔案各重封兩次，八包都與原包逐位元組相同。與 Seawall 相比，每平台的編輯器、玩家和專服分別有 7、3、2 個產品檔異動，SDK 沒有異動。預設世界的交握只有 `simulation_digest` 變更，新值為 `eeadc21db4539d1a8a46b71339f5f124c487ad5b8b267fc130fda12bb027ee85`。請同步升級專服與玩家，並使用相同世界設定核對交握。

## 輸入和產品邊界

同一份 `snapshot.json` 鎖定 511 項輸入。除了原生程式、編輯器 CLI 和 SDK 文件，本輪也鎖定 `scripts/build_m10_island.py`、兩份起始場景、道路工作流程與清單、城市世界及其鎖檔。建立快照時從副本呼叫 `--check`，驗證 `game/play/island_cooked.hpp` 中的島嶼資料。原生程式直接讀取編譯進去的地圖，遊玩時不依賴開發用的範例目錄。

[研究套件](M19_AUTHORING.md)的輸入篩選在快照中選出 193 份檔案，其中包含 17 份網路模組來源和島嶼地圖標頭。這些研究來源另行組裝，未複製進玩家或專服。

Windows 和 Linux 的編輯器都含 `network`、`world` 及 `advanced`。兩平台編輯器使用專服產品的 `b3d-server`，Windows 副檔名為 `.exe`。檢查會比對實際原生模組、編譯指紋以及內嵌專服的摘要。玩家只有 `b3d-client`，SDK 不含兩者。詳見[串流驗收](M20_EDITOR_STREAM.md)。

## 本機重建

依 [Seawall 的環境及權限要求](M20_SEAWALL_BUILD.md)準備開發工具並保留 `.runtime/m20/seawall/packages/`、`.runtime/m20/seawall-input/` 和 [Seawall 整合摘要](M20_SEAWALL_INTEGRATION.json)。從專案根目錄執行以下指令。每次使用全新的名稱。兩端編譯可並行，封裝前須完成所有步驟。Linux 會使用原生私有暫存目錄執行工作區測試。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$name = 'headland2'
$tool = 'scripts/m20_tide.py'
$build = ".runtime/m20/$name-build"
python -B $tool capture --name $name --profile breakwater --previous seawall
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

沿用前版的 M9–M11 封裝前檢查及 `seawall.json` 檔名。原始工作區、原生編譯與執行記錄放在新名稱的建置目錄。再次檢查時以既有名稱呼叫 `--verify`，最後一行移除 `--write`。
