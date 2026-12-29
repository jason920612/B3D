# 港口路燈編輯與跨程序核對

這是 M20-A04 的編輯器工作流。只需解壓 editor，編輯器內的原生宿主負責試玩。Linux 另需 Python 3、Tk 與顯示服務。場景沿用海島港口，編輯對象是 [street_lamp.gltf](../../game/editor/street_lamp.gltf) 中有燈罩網格的點光源，子物件隨父節點一起移動。

## 由本機副本調光

1. 在新版啟動器選「港口路燈」並指定存放範例的父目錄。或執行 `b3d-editor.exe sample --example street_lamp --workspace .\lamp-demo --json`。Linux 執行檔名為 `b3d-editor`。新工作空間不能與現有專案重名。
2. 進入「資產」，選擇 `game.asset.compile`，使用當前來源版本編譯。按 F5 觀察港口的暖色路燈。關閉試玩後回到同一個編輯分頁。
3. 在場景資源選 `street_lamp`，在「屬性」修改下列三個欄位，每次按「加入草稿」。編輯器的網格視口用材質色顯示燈罩。地面受光效果要在試玩時查看。
4. 按「預覽差異」，確認僅列出這盞燈的三項更動，按「提交」。重新開啟 `game.asset.compile` 的請求表單，確認 `sources[].revision` 為新來源，再執行編譯並按 F5。燈柱應由右側移到左側，燈罩與地面受光由暖色改為偏藍。

| 欄位 | 原值 | 新值 |
|---|---|---|
| `position`，公尺 | `[-10,29,2.6]` | `[-10,35,2.6]` |
| `base_color`，線性 RGBA | `[1,0.5,0.1,1]` | `[0.1,0.6,1,1]` |
| `light`，光度與線性 RGB | `{"type":"POINT","kind":"point","unit":"cd","intensity":120,"color":[1,0.5,0.1]}` | `{"type":"POINT","kind":"point","unit":"cd","intensity":320,"color":[0.1,0.6,1]}` |

固定 2.6 公尺高度，在燈具正下方的水平地面，點光源直接照度以光強除以距離平方估算，120 cd 與 320 cd 分別為 17.75 lx 和 47.34 lx。此處核對 `ground_lux` 與解析值，沒有將截圖的顯示像素直接換算成照度。

## 第二個 CLI 如何接手

在 Windows 解壓包根目錄執行。Linux 將 `.\python\python.exe` 換成 `python3`。

```powershell
.\python\python.exe -B -m b3d game editor scene street_lamp --workspace .\lamp-demo --json
.\python\python.exe -B -m b3d game play entities <instance_id> --entity-ids '["street_lamp"]' --workspace .\lamp-demo --json
.\python\python.exe -B -m b3d game asset verify street_lamp --manifest-digest <manifest_digest> --workspace .\lamp-demo --json
```

由試玩結果取得 `instance_id` 及 `manifest_digest`，與編譯輸出核對。來源 `revision` 和編譯包 `manifest_digest` 是不同用途的識別碼。實例仍固定在試玩開始時的包，舊實例不應跟著新提交改變。

## 實機驗收

[驗收腳本](../../scripts/m18_lamp.py) 使用包內編輯器程式碼開啟真實 Tk 視窗，透過工作區、請求表單和按鈕提交命令。編輯前後各建一個無視窗實例。關閉 GUI 後，外部 CLI 重新核對來源、編譯包及試玩版本，推進一步，讀回位置與燈光。再由同包的 `b3d-island` 從已驗摘要的編譯區塊組裝出的內容以固定視角擷取兩張畫面。這兩張圖來自相同編譯內容的另一次視窗播放，不是直接截取原無視窗實例。另指定不存在的 Blender 路徑，驗證 `MISSING_DEPENDENCY` 和兩版包可載入。這項檢查不代表已在乾淨裸機測試。

```powershell
python -B scripts/m18_lamp.py <解壓後的編輯器資料夾> --output .runtime/m20/lamp-check
```

Linux 使用 `python3 -B`。WSLg 使用獨立解出的 Tk 時，沿用[門測試的 Tk 環境](M18_START.md)。輸出目錄須為新目錄。預設軟體後端可用於兩平台。每個報告包括能力目錄 `actions.json`、播放器能力 `player.json`、操作軌跡 `gui.jsonl` 與 `cli.jsonl`、前後版本 `versions.json`、畫面 `before.bmp` 與 `after.bmp`，以及 `report.json`。

### 原候選的限制

`e02a3032` 未附路燈模型。兩平台均使用外部範例，重現時另外指定 `--source game/editor/street_lamp.gltf --legacy`。該版沒有讀取 `KHR_lights_punctual`，必須明示允許匯入損失。在 Windows 試圖直接修改缺少的 `light` 欄位會得到 `INVALID_ARGUMENT`。兩平台僅驗證位置和燈罩顏色、編譯、試玩、CLI 重讀、缺件與檔案保留，不能將這輪算為點光源照明通過。證據位於 `.runtime/m20/walk/lamp-win-legacy/` 及 `.runtime/m20/walk/lamp-linux-legacy/`。

### tide 離線包

候選 `d3ff537e` 的 Windows 與 Ubuntu WSLg 編輯器均以隨包路燈模型修改光強、位置和顏色。原模型摘要不變。兩端的獨立 CLI 讀回與軟體繪圖試玩資料一致，光強由 120 cd 改為 320 cd 後，地面直接照度從 17.751479 lx 升至 47.337278 lx。這項測試不涵蓋硬體日光陰影。

本機報告分別為 `.runtime/m20/tide/lamp-win/report.json`、`.runtime/m20/tide/lamp-linux/report.json`，各自附修改前後的 BMP 畫面。Windows 宿主和試玩程式的 SHA-256 前八碼為 `06a22e90`、`dfc2f035`，Linux 為 `c882237d`、`0e9460e9`。

### beacon 離線包

候選 `17b4d51a` 的 Windows 與 Ubuntu WSLg 編輯器均從包內原始模型 `2a91613b` 建立工作副本。兩端各六次 Tk 操作成功，另一個 CLI 讀回新版本後，試玩實例的地面照度由 17.751479 lx 增至 47.337278 lx。兩端的 `bundled`、`source_unchanged` 與 `photometry_verified` 均為真。這輪採軟體繪圖，詳見[各版光源、照度與影像雜湊](M18_BEACON_LAMP_TRACE.json)。

| 平台 | 宿主、試玩程式 SHA-256 前八碼 | 報告，路徑相對於 `.runtime/m20/beacon/` |
|---|---|---|
| Windows x64 | `34020e9c`、`2d2c9cd1` | `lamp-win/report.json` |
| Linux x64、Ubuntu WSLg | `1b5df035`、`2da6f0b1` | `lamp-linux/report.json` |

### harbor 離線包

本機預覽候選 `67d3b968` 的兩份 editor 包都附有路燈模型。使用解壓後的編輯器實測，不依賴專案樹中的遊戲宿主或另裝的 player 包。兩平台的模型 SHA-256 皆為 `2a91613b9c51e21d8fe05aa27b0f8a1976804ed4d60c5bcf7914c5dece523ac4`，測試前後相同。模型、宿主及試玩程式均與包內清單一致。詳見[兩平台版本與照度紀錄](M18_LAMP_TRACE.json)。

| 平台 | 宿主、試玩程式 SHA-256 前八碼 | 驗收報告，路徑相對於 `.runtime/m20/harbor/` |
|---|---|---|
| Windows x64 | `2410fda8`、`84f509d4` | `lamp-win/report.json` |
| Linux x64、Ubuntu WSLg | `ffff133d`、`ae9da381` | `lamp-linux/report.json` |

每端各執行六次 Tk 動作，先編譯及啟動，規劃並提交修改，再編譯及啟動新實例。兩端的 `bundled`、`source_unchanged` 與 `photometry_verified` 皆為真。屬性面板、來源版本、編譯清單與實例均核對成功。軟體後端的直接照度讀值由 17.751479 lx 變為 47.337278 lx。兩端報告旁均有 `before.bmp` 與 `after.bmp`。缺少指定 Blender 時回覆 `MISSING_DEPENDENCY`，兩版編譯包保持可用。

### 開發副本

Windows 完整開發建置的獨立副本 `0141ae59` 與 Linux 的早期更新副本 `7a2e8652` 已實測。地面照度從 17.751479 lx 改為 47.337278 lx，另行啟動的 CLI 和固定視角試玩均讀到相同的光源資料。兩份開發副本與原候選分開驗收。

| 開發副本 | 屬性視窗讀回 | 前後比較與試玩資料 |
|---|---|---|
| Windows x64 | `.runtime/m18/full-lamp-win-run/inspector.jsonl` | `.runtime/m18/full-lamp-win-run/report.json` |
| WSLg Ubuntu x64，M14 計時更新前 | `.runtime/m18/full-lamp-linux-run/inspector.jsonl` | `.runtime/m18/full-lamp-linux-run/report.json` |
