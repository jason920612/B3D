# M16-A02 硬體射線候選與雙精度比較

此為選配的 Windows D3D12 驗證路線，預設建置仍使用 CPU BVH。僅支援 `game.render.trace` 的自給幾何快照，沒有變動串流、參考積分器或既有發行包。硬體查詢只負責三角形候選。精算、材質取樣、介面配對與完整參照均使用 CPU。本機 RTX 4060 已通過下列逐射線對照。

## 本機原生結果

Windows x64 10.0.26200、MSVC 19.44.35228、Release、NVIDIA GeForce RTX 4060、驅動 32.0.16.1047、DXR 1.1、SM 6.5，D3D12 偵錯層開啟。未執行 Blender。主測例不含故意造成溢位的負例。

| 項目 | 結果 |
|---|---|
| 原始 A02 | 56 條射線中 48 條有硬體遍歷，8 條空場景只核對缺區與未知介質。84 個硬體候選及 28 個共邊鄰接補查，精算後無遺漏。 |
| 加入離軸、端點及背面案例 | 共 70 條射線，62 條硬體遍歷，96 個原始候選與 34 個共邊補查。原始候選集遮擋與未定狀態均相符，逐圖元、介面穿越與精算事件均相符。 |
| 距離與面向 | 96 個硬體候選的距離區間皆涵蓋解析平面距離。距離相對雙精度參照的最大絕對差為 5.891×10⁻⁸ m，最大區間全寬為 1.529×10⁻⁵ m。面向、重心比對均通過。 |
| 故障案例 | 容量 1 的射線遇兩層牆，回報 `overflow=true`、`match=false`。全部派送的 D3D12 驗證錯誤為 0。 |

首次硬體執行把朝向旗標設為逆時針，硬體正反面與幾何法線相反，34 個共邊圖元未獲准補查。保留失敗資料於 `.runtime/m16/dxr-55aa7593adc940b385eb3679f2f457e9.json`。改用 DXR 預設繞序後通過，未放寬容差。加上逐候選獨立解析距離查核後，最終原始紀錄為 `.runtime/m16/dxr-bb42aaed21184fe7b638d6b54a631fd1.json`。同執行檔的 CPU 回歸結果在 `.runtime/m16/trace-e479a928a58449779f29508b1304c999.json`。

| 檔案 | SHA-256 |
|---|---|
| 獨立執行檔 | `18898c0932579e8bb1d17c81de4ef053f359ac3f81c58b9a62d211c167c494b6` |
| 查詢著色器 DXIL | `aa01ca392acf8f90b0f23cf356b4d0a07bf6d72136c4abb69c7c47b9b3a8dd69` |
| 最終原始紀錄 | `b7b34f878d9a972d7634bc6fde09eb4e4d43b152d75aae6923f4cad4444492ab` |

## M20 Windows 編輯器解壓驗證

全模組 Windows Release 建置使用 `B3D_ADVANCED_DXR=ON`，13 個模組、CTest 30/30 通過。核對 45 個建置產物摘要後，先由 `.runtime/m20/beacon-win/b3d-game.exe` 重播，再從離線候選解壓目錄以 `b3d-editor.exe schema game.render.trace --json` 查契約。實際查詢使用該編輯器隨附的 `python/python.exe -B -m b3d execute --stdin --json`。工作空間建立於包外的臨時路徑。這是 CLI 驗證，不涉及視窗互動。

兩條路徑的 23 次請求參數、精算事件、完整 CPU 參照、逐射線比較和批次判定均相同。解壓版 62 條 GPU 射線、8 條空場景射線、96 個原始候選解析距離及 34 個共邊補查通過，無缺漏、無重覆候選。另 1 條溢位負例正確拒絕。偵錯層未報驗證錯誤。實測裝置仍為 RTX 4060，驅動 32.0.16.1047。

| 證據 | 位置或 SHA-256 |
|---|---|
| 全模組建置清單與 CTest | `.runtime/m20/beacon-win/build-manifest.json`、`.runtime/m20/beacon-win/ctest.log` |
| 全模組宿主原始紀錄 | `.runtime/m20/beacon-win/dxr-report.json` |
| 解壓版編輯器原始紀錄 | `.runtime/m20/beacon/dxr-report.json` |
| 解壓版紀錄 SHA-256 | `6542f27e532bc697c9f235f279f9be7adb7a28084d20b34442ec6f96bc040f76` |
| 編輯器啟動程式 | `fa0dda7fb4f7535c6066a08e747505b38e5a224475849739d7e0f8733d102ee3` |
| 原始與解壓後的全模組宿主 | `34020e9cd6467135d6f439b2f5b96f4c756b07819bc7968e0da19d574fbd106c` |

可從專案根目錄重跑。省略 `--out` 會另存新報告，保留原始紀錄。

```powershell
$editor = '.runtime/m20/beacon/離線 測試/windows-x64/editor'
python -B scripts/m16_dxr.py --editor $editor --debug
```

## 獨立建置

在專案根目錄的 PowerShell 執行。使用獨立的建置目錄，須有 Vulkan SDK 隨附的 DXC 或在 PATH 中提供 `dxc.exe`。建置時以 `cs_6_5` 編譯 `game/advanced/dxr.hlsl`，輸出嵌入該原生執行檔。

```powershell
$dir = '.runtime/m16/dxr'
./scripts/build_game.ps1 -Modules advanced -BuildDir $dir -ConfigureOnly
cmake -S game -B $dir -DB3D_ADVANCED_DXR=ON
cmake --build $dir --target b3d-game --parallel 2
python scripts/m16_dxr.py --exe "$dir/b3d-game.exe" --debug
```

可用 `--adapter-id` 選擇 M7 提供的 D3D12 介面卡識別碼。啟用偵錯層需要 Windows Graphics Tools。獨立環境測試輸出到每次新建的 `.runtime/m16/dxr-*.json`，也可用 `--out` 指定不存在的新檔案。CPU 對照腳本仍是 [m16_trace.py](../../scripts/m16_trace.py)。

## 請求與判讀

在 [光學查詢](M16_TRACE.md) 的 `parameters.scene` 加上 `dxr` 物件便會要求硬體。以下是單一三角形的 `parameters`。

```json
{
  "scene": {
    "dxr": {"debug": true, "capacity": 128},
    "triangles": [
      {"entity_id":"wall","geometry_instance_id":"front","primitive_id":1,
       "a":[1,-1,-1],"b":[1,-1,1],"c":[1,1,1],"material":{}}
    ]
  },
  "rays":[{"ray_id":"thin","origin":[0,-0.25,0],"direction":[1,0,0],"t_max_m":2}]
}
```

| 欄位 | 意義 |
|---|---|
| `scene.dxr.adapter_id` | 省略時依序找硬體介面卡。要求 D3D12 DXR Tier 1.1、Shader Model 6.5。無相符硬體或未啟用選配建置時回 `CAPABILITY_UNAVAILABLE`，不偷偷以 CPU 回覆。 |
| `scene.dxr.origin_m` | 預設為第一條射線的原點。先對所有三角形與射線以雙精度減去相同原點，再轉 float32。 |
| `scene.dxr.capacity` | 每射線候選槽數，1 到 4096，預設 128。每批至多 65,536 條射線、1,048,576 個三角形、4096 個幾何實例及 64 MiB 候選緩衝。超過批次容量拒絕，單條射線溢出仍報總數且判不符。 |
| `scene.dxr.debug` | 預設關閉。開啟後承接 M7 的偵錯層生命期及錯誤讀回。 |
| `hardware` | 裝置、驅動、著色器摘要、實際派送、BLAS 數及可取得的 GPU 時間。空幾何只有能力檢查，`dispatches=0`。 |
| `raw[]` | GPU 原始候選，保留原始圖元索引、局部基準、重心座標、面向、距離、硬體回報總數與溢位狀態。順序不代表距離。 |
| `rays[]` 與 `reference_rays[]` | 前者只從硬體候選及可證實的共邊鄰接重建。後者以完整 CPU BVH 獨立搜尋。 |
| `comparison[]` | 每筆原始候選數、去重數、鄰接補查、缺失圖元、原始遮擋分類、區間與重心查核、介面穿越及逐事件比對。任何溢位或未解數值均不得通過。 |

每個幾何實例各建一個 BLAS，TLAS 採單位矩陣。原始三角形已在同一世界座標。所有候選使用 non-opaque 遍歷，不提交最近命中。硬體遍歷區間放寬以免端點量化掉出候選，CPU 用原始端點與開閉條件精算。只在硬體候選確實落在同一實體、幾何與介面的共邊或共頂點時補查相鄰圖元。不同介面、重合的獨立圖元與完全漏掉的一層牆不可藉此補回。

距離區間依局部座標尺度、單精度機器誤差與入射餘弦先驗估計，與 CPU 的雙精度區間分列。過於掠射或細長以致數值條件不良時不授予相符判定。這是特定測例的保守估算，未證明對任意硬體浮點實作都嚴格成立。

## 驗收邊界

共用 A02 的 56 條射線，其中 48 條有三角形並需實際 GPU 遍歷，8 條驗證空場景的缺區與起始介質未知狀態。另有 14 條三軸遠移、離軸入射、背面、遮罩臨界值和開閉端點案例，以及 1 條強制候選溢位負例。每筆比對保留原始協議、回覆、平台與執行檔摘要。只有實際 DXR 派送、各原始遮擋分類與精算事件均一致、距離區間涵蓋參照且負例正確拒絕時，腳本才會寫入 `pass`。此驗收不代表遊戲畫面已走硬體光追或達到 G2 幀率。
