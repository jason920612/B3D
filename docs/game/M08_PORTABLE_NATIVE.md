# M08-A04　既有原生程式讀取可攜清單

[驗收腳本](../../scripts/check_m8_portable_native.py) · [完整結果](M08_PORTABLE_NATIVE.json) · [Blender 輸入紀錄](M08_PORTABLE_BLEND.json) · [Causeway 八包](M20_CAUSEWAY.json)

2026-12-30 在同一部 Windows 與 WSL2 主機上，使用同一批新編譯的可攜資產，分別驗證既有編輯器原生宿主及無視窗玩家。兩端四份清單都通過原生讀取，八次試玩各在第 5,207 步領取一次獎勵並返港。下表只列摘要前 12 碼。

| 內容 | 節點／網格／貼圖 | M8 世界清單 | 兩端相同的任務終態 |
|---|---|---|---|
| `gate` 塔門 | 4／4／0 | `61516b3f3422` | `998c0ed99481` |
| `lamp` 路燈 | 4／3／0 | `e71e4cc85083` | `67b34282ff51` |
| `blend-lamp` 原貼圖 | 2／2／1 | `a6354727119f` | `580d0e5db6f2` |
| `blend-lamp` 更換貼圖 | 2／2／1 | `5ff08cf6723b` | `c77ee568d18b` |

## 驗證路徑

1. 新版 CLI 從 [Causeway 配方](../../examples/game/causeway.json) 產生的 glTF 匯入燈和門，匯入、編譯都指定 `--portable true`，編譯另用 `--release true --package-path`。另外兩份直接取自同一份 `quay.blend` 的原貼圖及更新貼圖編譯結果。兩端讀取相同的資產目錄副本。
2. 從已核對的 Causeway 索引固定原宿主及玩家的執行檔摘要。各平台只複製原生執行檔進暫存目錄，沒有重新封裝遊戲。宿主以 `game.asset.verify` 核對世界、清單摘要、節點及網格數。同一個摘要改用錯誤世界時，八次都收到 `REVISION_CONFLICT`。兩端讀取的清單格式均為 `b3d.assets/1`，來源識別採 `b3d.portable/1`。現行載入器要求的清單平台欄位仍為 `windows-x64`，WSL 的 Linux 執行檔亦可讀取。
3. `b3d.m20.world_data` 從各可攜包讀取世界指標、清單和資料塊，將版本寫入 `_b3d_world`。原玩家透過 `--headless --content scene.json` 試玩。存檔中完整的場景必須與輸入相同，包含版本、網格和貼圖。塔門中心為 [605, 32, 1.8] 公尺，容許歐氏距離小於 10⁻¹² 公尺的浮點捨入差。路燈回報 2.6 cd、地面 0.65 lux。此路徑驗證外部內容，沒有修改原包的預設入口或世界表。
4. Windows CDB 與 WSL strace 逐次追蹤玩家。每次都觀察到場景讀取和存檔鎖。Windows 各次觀察到 18–19 個路徑和 25–26 個模組，Linux 各 53 個路徑和 47 個模組。八份紀錄均未觀察到載入 Blender、Python 執行階段或開啟原始 .blend、glTF、PNG。建立 .blend 來源仍使用 Blender，CLI 與測試工具仍由 Python 驅動。這項實測不代表獨立乾淨機驗收，也沒有判定畫面或效能。

## 重跑

在 Windows 專案根目錄使用原本解壓的 `.runtime/m20/causeway` 和 `.runtime/m20/trace-tools`。先確認本機追蹤工具來源。下例的 `--blend` 應指向有 `report.json`、`old/assets` 與 `updated/assets` 的輸出目錄。換用其他編譯結果時，要一同提供該次核准的報告摘要。僅驗證門和燈時可省略兩個 Blender 相關參數。

```powershell
python -B -X utf8 scripts/check_m8_portable_native.py --blend .runtime/m8/pb-9fyj3vpk --blend-report-sha256 2e0dd6bef27a5a7e83db26e6a57e646e151dc52d92d9e857d3b7f93174b8075b --output .runtime/m8/portable-native-new
```

請選用新的輸出目錄。本次 CLI 日誌、場景及八份追蹤紀錄在 `.runtime/m8/portable-native-04/`。摘要檔 SHA-256 為 `0168a8b6bb3cc023e5fb2446e175c532f2a90af11b74e2903cac20b59ce977cd`。先前一次 Windows 發布暫存資產時遇到 `WinError 5`，保留該次失敗紀錄後換新目錄重跑，完整通過。
