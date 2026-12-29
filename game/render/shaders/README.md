# M07 著色器候選

建置採用 Vulkan SDK 1.4.363.0 內的 DXC 1.9.0.5512、SPIRV-Tools 與 SPIRV-Cross。執行檔與 DXC DLL 的 SHA-256 鎖在 [build.py](build.py)。請從已安裝該 SDK、設好 VULKAN_SDK 的終端建置。僅擷取已編譯的版本時不執行 Python 或編譯器。

從專案根目錄單獨檢查著色器，輸出位置請選新的目錄。

~~~powershell
python -I game/render/shaders/build.py --output .runtime/shader-check
~~~

[baseline.hlsl](baseline.hlsl) 的兩個入口都以 SM 6.0、HLSL 2021、逐列矩陣編譯。DXIL 經 DXC 預設驗證及 dumpbin 反射，SPIR-V 經 spirv-val 及 spirv-cross 反射。驗證器比對實際的常數布局、描述類別與數量、輸入及輸出型別和階段銜接。附件的位元寬度由兩個後端建立管線時指定。

| 資源 | D3D12 | Vulkan set 0 | 用途 |
|---|---|---|---|
| Constants | b0 | 0 | VS、PS 共用 224 bytes。vp、forward、light、lampPosition、lampIntensity 位移為 0、64、80、96、160 |
| albedo | t0 | 1 | PS 的 sRGB Texture2DArray |
| bilinear | s0 | 2 | PS 雙線性、重複、LOD 0 |

頂點位置 0–2 依序為 POSITION、NORMAL、TEXCOORD。逐實例位置 3–12 依序為 MODEL0–3、INORMAL0–2、COLOR、ID、LAYER。INORMAL0.w 和 INORMAL1.w 為 M08 重複填充貼圖的寬、高比例，M07 使用 0。Vulkan 採負高度 viewport，頂點著色器不額外翻轉 Y。輸出依序為 RGBA16F 線性色、R32F 正視軸深度、RGBA16F 法線、R32_UINT 實例編號、RGBA8_UNORM 顯示色。

玩家共用同一份管線布局。M07 擷取沿用 `light.w` 的 0（無光照）與 1（預覽）。玩家用 2（晴）或 3（雨）啟用顯示色的光照、海面及霧效，`forward.w` 儲存 24 位元 RGB 地平線色。`COLOR.a` 的 0、1、2、3 分別代表一般表面、自發光、海面及燈塔燈泡。`display_only` 每像素只讀回 4 bytes，背景 alpha 為 0，通過深度測試的燈泡為 0.5，其餘物件為 1。玩家依此合成天空及燈暈，再由平台端疊加 HUD。

## 路燈預覽

M07 的 `preview` 與 M10 的玩家顯示共用最多四盞點光。直接擷取資產時使用可見節點的世界座標，遊玩時讀取已合併場景的 `lights`。節點必須明示 `light.kind=point`、`unit=cd`、`intensity` 與線性 RGB `color`。Blender 的瓦數無法直接當作 cd。暖色與冷色使用指定 RGB 色度，不從三個通道推論光譜或 Kelvin 色溫。

兩個 4 × 4 常數矩陣各有四列，分別存放相機相對燈座標與正規化光度。沿用 M11 的 `Y = 0.212639R + 0.715169G + 0.072192B`。各色通道先除以 Y 再乘 cd，依入射餘弦和距離平方反比求照度。預覽近場以 0.1 m 限制分母，受光點與燈心重合時取零。以 Lambert `base_color × E / π` 乘固定增益 1/8 後加到原線性底色。這條預覽路徑沒有遮擋陰影，玩家自發光表面保留原色，`unlit` 不套用路燈。

從舊版遷移時應重建並啟用符合新布局的候選，舊的 96 bytes 自訂候選會以 `REVISION_CONFLICT` 拒絕。使用 `python scripts/check_m7_lamp.py --exe <路徑>/b3d-game.exe` 在含 `assets` 的 Windows 原生版測量。腳本建立全新灰卡場景，分別讀回 D3D12 和 Vulkan 的 RGBA16F，先扣除關燈參考再還原照度，並核對切換路燈不影響 `unlit`。

Windows x64、RTX 4060 實測兩後端共 32 個讀值。18% 灰卡高度差 1、2、2.6、4 m，水平偏移 0 或 8/9 m。暖色 `[1,0.5,0.1]` 120 cd 與冷色 `[0.1,0.6,1]` 320 cd 的最大照度相對誤差為 0.106%。2.6 m 正下方分別還原 17.76 與 47.32 lx，解析值為 17.75 與 47.34 lx。兩後端 `unlit` 中央及邊緣取樣均保持相同。此驗證使用 M07 灰卡擷取，未用帶有霧、HUD 或天空的顯示畫面推算照度。

## 由 CLI 建置與切換

透過 game.shader.build 傳入下列 parameters。預設只建置候選，指定 activate 為 true 時需要兩個後端皆成功。回傳 manifest_path、shader_digest、activated 及 manifest。切換只影響之後新開的批次與視窗，既有批次持有相同目錄。使用相同原始碼與定義再建置並啟用即可還原。內建版本可用 builtin。

~~~json
{
  "source_digest": "builtin",
  "entries": ["VSMain", "PSMain"],
  "defines": {},
  "backends": ["vulkan", "d3d12"],
  "activate": false
}
~~~

自訂候選以 source 字串提供單一 UTF-8 HLSL 檔案，source_digest 使用該字串 UTF-8 位元組的 SHA-256 小寫十六進位。單檔上限為 64 KiB，禁止 include，最多 32 個簡單定義。建置在工作物件內進行，整體限制為 30 秒、512 MiB、4 個程序。建置失敗時從 error.details.diagnostics 取得錯誤訊息。測試見 [M07-A04](../../../scripts/verify_m7_shader.py)。
