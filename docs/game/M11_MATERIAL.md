# M11 材質圖與候選版本

以 `game.material.compile` 編譯一組 CPU 材質。先用 `b3d schema game material compile --json` 查詢 CLI 欄位。下例是操作的 `parameters`，同時指定兩個設定檔。將 `overrides.rail.wet` 改為 0.65 後重送，兩次回傳的 `candidate` 可分別固定到夜間及清晨。第二次沿用相同的 `pipeline_key`。

```json
{
  "material_ids": ["rail"],
  "profiles": ["G1", "G2"],
  "materials": {
    "rail": {
      "coverage": "mask", "cutoff": 0.5,
      "source": {"asset_id": "lighthouse", "slot": 2},
      "nodes": [
        {"id":"uv","op":"uv","set":"UV0"},
        {"id":"bars","op":"texture","type":"scalar","color_space":"data","uv":"uv","pixels":[[1,0,0,1]]},
        {"id":"steel","op":"constant","type":"color","value":[0.4,0.45,0.5]},
        {"id":"metal","op":"constant","type":"scalar","value":1},
        {"id":"wet","op":"parameter","type":"scalar","value":0.65},
        {"id":"out","op":"surface","base_color":"steel","metallic":"metal","roughness":"wet","opacity":"bars"}
      ]
    }
  },
  "overrides": {"rail": {"wet": 0.2}}
}
```

未提供 `nodes` 時，可直接提供線性 RGB 的 `base_color`、`emission` 及數值 `roughness`、`metallic`、`opacity`、`ior`，對應同名參數。圖上限 256 個節點，各連線值為節點 ID。全圖含未連接的節點均檢查型別、缺線及循環，必須有且僅有一個 `surface`。連線錯誤記在 `MATERIAL_INVALID` 的 `material_id`、`node` 與 `link`。

| op | 欄位與行為 |
|---|---|
| constant、parameter | 指定 `type` 和 `value`。支援純量 `scalar`、二維 `uv`、三維 `color` 與三維 `data`。只有 parameter 接受同型別覆寫。 |
| uv、uv_transform | `UV0` 是唯一座標集。變換節點引用 `uv`，依序套用二維常數 `scale` 與 `offset`。 |
| texture | 引用 `uv`，`pixels` 按列存放，第一列從 v=0 開始，最多 1,048,576 像素。色彩須明示 `srgb` 或 `linear_srgb`，純量與資料須標 `data`。`sampler` 為 repeat 或 clamp，採最近點取樣。 |
| add、multiply、mix | 同型別的 `a` 和 `b` 逐分量運算。multiply 另接受純量係數。mix 以純量 `factor` 線性插值。 |
| tangent_normal | 輸入 `data` 由 [0,1] 映到 [−1,1]，依 `y` 設定 +Y 或 −Y 再正規化，接至 surface 的 `normal`。輸出仍在切線空間。 |
| surface | 提供同名插槽。預設基色為 0.8 灰，金屬度和發光為 0，粗糙度 0.5，透明度欄位 opacity 為 1，折射率為 1.5。 |

`opaque` 全覆蓋，`blend` 保留線性不透明度，`mask` 在 opacity ≥ cutoff 時覆蓋。當遮罩直接引用純量貼圖時，各 mip 依原圖覆蓋率四捨五入到最接近的 texel 數，排序同值按列優先。算術合成的遮罩只對輸入貼圖做盒式平均。渲染端可用 `load_material(root, candidate, id)` 載入一次，再以 `sample(u, v, mip)` 查詢顏色與 `covered`。

## 發布與限制

回傳 `materials[].source_map`、貼圖摘要、圖與覆寫摘要、各設定檔的變體鍵與快取命中，以及 UV 中心點的 `preview`。快取保存拓撲順序，鍵納入整份圖、CPU 後端、頂點格式、線性色彩設定、設定檔及模型和編譯器版本。覆寫在連結階段套用。所有材質分配成功且通過 4×4 取樣後才以內容摘要原子發布整組候選。失敗不會改寫舊版，載入仍會檢查摘要和版本。候選不會自動切換既有實例。

此路線只提供 CPU 取樣，沒有生成 GPU 變體。未支援的節點以 `MATERIAL_UNSUPPORTED` 回報烘焙限制。視角相依節點須標記 `view_dependent: true`。編譯不自動操作 Blender 或修改原件。若要明選影格和通道，請用 [Blender 副本烘焙](M11_BAKE.md)。小圖無法窮舉所有 UV 的算術組合，取樣時仍會拒絕非有限或越界結果。

原生測試在專案根目錄執行，使用獨立暫存資料夾。

```powershell
& scripts/build_m6.ps1 -EnvironmentOnly
$dir = ".runtime/m11/material-check"
New-Item -ItemType Directory -Force $dir | Out-Null
cl.exe /nologo /std:c++latest /permissive- /EHsc /utf-8 /DNOMINMAX /DWIN32_LEAN_AND_MEAN /Igame /Igame/vendor tests/test_m11_material.cpp game/lighting/material.cpp game/src/platform.cpp "/Fo$dir/" "/Fe$dir/check.exe" bcrypt.lib advapi32.lib ole32.lib
if ($LASTEXITCODE -eq 0) { & "$dir/check.exe" }
```
