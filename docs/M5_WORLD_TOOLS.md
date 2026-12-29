# 將已安裝的工具用作世界算子

在 [道路世界範例](../examples/world-tools/world.json) 中，城市內建節點負責住宅和街道，額外的 `world_tools` 令 [道路生成工具](../examples/tools/road/manifest.json) 在街道上產生青綠色車道。CLI 可以在新終端修改道路寬度，無須重寫場景或再提供原始定義檔。

## 用兩個終端接手

從專案根目錄開啟 PowerShell。第一個終端建立工作空間、註冊並啟用工具。為避免更動既有專案，請使用新工作空間。

```powershell
$ws = Join-Path $PWD 'boulevard-demo'
.\b3d.cmd workspace init boulevard-demo --path $ws --json
.\b3d.cmd tool register examples/tools/road --workspace $ws --json
.\b3d.cmd tool install city.road-surface@1.2.0 --workspace $ws --json
$plan = (.\b3d.cmd world plan boulevard --file examples/world-tools/world.json --workspace $ws --json | ConvertFrom-Json).result
$plan.lock.world_tools.cycleway
.\b3d.cmd world build boulevard --plan-id $plan.plan_id --workspace $ws --json
```

第二個終端使用相同目錄與已發布的世界。

```powershell
$ws = Join-Path $PWD 'boulevard-demo'
.\b3d.cmd tool search road --workspace $ws --json
$plan = (.\b3d.cmd world plan boulevard --set width_m=6 --workspace $ws --json | ConvertFrom-Json).result
$plan.cache
.\b3d.cmd world build boulevard --plan-id $plan.plan_id --workspace $ws --json
$world = (.\b3d.cmd inspect --target boulevard --workspace $ws --json | ConvertFrom-Json).result
$world.lock.world_tools.cycleway.area
$world.artifacts
```

使用 `python scripts/world_tool_demo.py` 可自動執行上述流程、重開兩版 Blender 原生檔並量測。100 公尺長的車道從 3 公尺拓寬為 6 公尺，面積由 300 變為 600 平方公尺，舊版原件須保持不變。

## 世界定義及重建規則

在原有世界頂層加入 `world_tools` 陣列，每個節點以唯一 id、明確版本 op、數值 inputs 及選填 sRGB 色碼 color 表示。下例保留完整世界中車道的位置。

```json
{
  "id": "cycleway",
  "op": "city.road-surface@1.2.0",
  "color": "#139E93",
  "inputs": {
    "length_m": 100,
    "width_m": {"param": "width_m"},
    "start_y": 9.11,
    "start_z": 0.125,
    "segments": 20
  }
}
```

參數放在世界既有的 parameters，必須有 type（number 或 integer）、unit、min、max、value。輸入可用固定數值或 `{"param":"參數名"}` 綁定。新參數至少由一個工具使用。世界工具只會產生附加網格，支援最多 256 個節點，所有工具網格的頂點與面合計上限為 400,000。此入口沿用 [mesh-v1 公式與權限邊界](M3_TOOLS.md)。

首次引入的節點需啟用指定版本。規劃時將輸入、相依鎖、套件摘要、幾何摘要、裝配器及網格固定在計畫中。已發布世界若維持相同節點與指定版本，後續重建沿用原鎖，即使另有更新版本啟用也不自動替換。明確變更工具版本須修改定義檔並重新規劃。若輸入與相依鎖未變，重用網格資料，再與城市及資產一起裝配成獨立原生檔。建置受理與發布時會重新確認依賴仍可用。

Blender 的 World tools 集合可直接編輯。物件的 b3d_world_tool 屬性保存穩定 ID，例如 `boulevard/tools/cycleway`。b3d_source 保存可查詢的來源及摘要。額外網格不參與住宅專用的 GUI 覆寫。手動修改請另存，不會自動合併至下一次生成。未包含 world_tools 的既有世界維持原裝配器及資料格式。
