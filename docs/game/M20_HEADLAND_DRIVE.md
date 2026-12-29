# 沿海駕駛中途升級的畫面比對

使用 [Seawall 升級 Headland 實裝驗收](M20_HEADLAND_UPDATE.md) 匯出的第 1,400 步車內存檔。Windows x64 的兩版原封玩家經檔案摘要比對後，先各讀同一份檔案顯示一幀，再各自重播由 Seawall 從該檔案錄下的 120 步駕駛輸入。兩版同一觀測時點的遊戲狀態摘要、座標、速度、俯仰和朝向均相同。

| 時點 | Seawall | Headland |
|---|---|---|
| 讀檔第一幀，第 1,401 步 | ![舊版車輛位於街道兩側建築之間](headland-drive/seawall-load.png) | ![新版車輛左側有聚落，右側開向海面](headland-drive/headland-load.png) |
| 回放終點，第 1,520 步 | ![舊版車輛已進入海橋](headland-drive/seawall-replay.png) | ![新版海岸聚落仍在道路左側](headland-drive/headland-replay.png) |

兩版車都沿道路中心向前，位置從 (334.085, 32, 0) m 到 (369.709, 32, 0) m。雨中可見前方燈塔，車輛與路面標線的相對位置維持一致。兩版導航均從直行 265.9 m 變為 230.3 m，車速顯示維持 65 km/h。新版左側街屋沿海岸向燈塔延伸，右側海面提前進入視野。兩個取樣點均未見建築遮住車輛或行車方向。

[比對摘要](M20_HEADLAND_DRIVE.json) 保留兩組 Windows 後端的玩家、存檔、回放及影像雜湊。無後端回退，原始截圖為 960 × 540 的 BMP。上表為 D3D12 原尺寸無損 PNG，對應 Vulkan 的四張 PNG 逐檔相同。兩版之間首幀有 194,402 個像素的 RGB 值不同，回放終點有 120,454 個。這是整幅畫面的差異數，包含場景和天候。實際繪製幀數隨排程變化，此次以遊戲步數比對，未量測操作延遲、幀率或道路外的穿模情形。

## 重現

先完成實裝驗收的 Windows 差分流程，沿用其 PowerShell 變數。關閉其他會爭用圖形裝置的測試後，依序執行兩種後端。各後端將產生四張原始 BMP 與一份 `drive.json`。

```powershell
foreach ($backend in 'd3d12','vulkan') {
    & $win -B scripts/check_m20_headland_drive.py --backend $backend `
        --save "$dir/car-windows.json" --report "$dir/delta-windows.json" `
        --output "$dir/$backend"
    if ($LASTEXITCODE -ne 0) { throw "Drive comparison failed on $backend" }
}
```
