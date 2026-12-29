# M08-A03　靜態資產交換

從 `game.asset.import` 匯入候選，以 `game.asset.inspect` 檢查指定版本的 `metadata`、`dependencies`、`source_map` 及 `losses`。再用 `game.asset.export` 指定新檔，保留原始專案。匯出時先寫同一磁碟的暫存目錄，以排他性硬連結發布相依檔，最後發布入口。已有同名檔案時回報 `REVISION_CONFLICT`。目的檔案系統須支援硬連結。

## 來源設定

| 參數 | 行為 |
|---|---|
| `format`、`path` | 靜態三角網格支援 `glb`、`gltf`、`usd`、`usda`、`usdc`。USD 匯出需使用對應副檔名。 |
| `dependency_root` | 預設來源所在目錄。相依檔解析後必須仍在授權根目錄內。每筆記錄路徑、SHA-256 及引用鏈。缺件回報 `MISSING_DEPENDENCY`。 |
| `scene` | glTF 場景索引或唯一名稱。未指定時採檔案預設場景，沒有預設值時採索引 0。 |
| `variants`、`frame` | USD 變體例如 `{"/Root":{"shape":"large"}}`。用 session layer 選擇，指定時間取樣，保留原圖層。 |
| `pairing` | 首次匯入保存 `metadata.pairing`。重新匯入優先採明示對照及檔內永久 ID，否則只接受雙方皆唯一的非空名稱。遇同名或無對應時讀取 `REVISION_CONFLICT` 的 `pending`，例如用 `{"nodes/2":"old-id","nodes/3":null}` 指定延續及新物件。 |
| `allow_loss` | 預設不接受選擇性移除。明示 true 才能移除可降級項目，逐項列於 `losses`。未知必要擴充、奇異變換、越界、缺件一律拒絕。 |

## 格式邊界

* glTF 使用標準庫讀寫，外置版的二進位資料在同名 .bin，GLB 使用內嵌區塊。依 bufferView 範圍和對齊讀取，檢查索引、稀疏更新順序、三角形、矩陣及節點階層。Y 向上轉為 `(x,-z,y)`，UV 採 `(u,1-v)`，切線手性隨 UV 翻轉。鏡射保留於矩陣，繪製時依完整變換行列式判定正面。支援靜態基色、金屬粗糙合併圖、法線、自發光及不透明 PNG／JPEG。保留 glTF 相機欄位。此模組未轉換燈光擴充、骨架及形變。
* USD 由選用的 OpenUSD `usd-core==25.11` 組合來源，採套件內的 `LicenseRef-TOST-1.0` 授權。依賴限定本地檔案，預檢會檢查其他變體引用。用已解析的 Y／Z 上軸及每單位公尺數轉換節點平移與網格，未填單位採 0.01。輸出明寫 Z、1.0，保留共享幾何引用，列出靜態展平。支援無細分三角網格、st、法線、UsdPreviewSurface 基色和不透明貼圖。未實作任意材質節點、USD 相機與燈光轉換、切線及額外材質貼圖輸出。
* 限制為 4,096 個檔案、合計 512 MiB，glTF 合計最多 1,200 萬個取用分量。交換依賴僅創作端需要。這裡測試資料語意，畫面及 Blender 編輯器結果由其他驗收項目記錄。

## 重現

在原始碼根目錄使用 Windows x64、Python 3.11.9 及獨立套件目錄。

```powershell
$usd = Join-Path $env:TEMP ("m8-usd-" + [guid]::NewGuid())
python -m pip install --target $usd usd-core==25.11
$env:PYTHONPATH = $usd
python -m unittest discover -s tests -p test_m8_exchange.py -v
```

本機實測七項通過，未略過 USD。缺少 OpenUSD 時會略過三項，不能視為已通過 USD。負縮放非對稱 2 m 標尺含兩個共享網格實例、共同父級、法線、UV 及一張貼圖。GLB、外置 glTF、USD 公分 Y 軸、USD 公尺 Z 軸往返皆通過 0.1 mm 端點門檻。測試直接核對外置二進位座標與 UV，另驗證同名配對、索引越界、必要擴充、缺貼圖、USD 變體、影格、payload、預設單位及原件摘要。詳見[測試輸入與判定](../../tests/test_m8_exchange.py)。
