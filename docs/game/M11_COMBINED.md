# M9、M10、M11 共用工作目錄驗收

本輪測試確認一個專服正在維持駕駛席時，其他 CLI 能否用同一工作目錄完成物理求解、唯讀旋轉查詢與 D3D12 光學校正，並在個別求解失敗後繼續駕車。使用 Windows x64 上同一份 Release 組態編出的 13 模組原生宿主、單機玩家、伺服器與客戶端。兩個網路程序由同一組態產生，未使用裁剪後的專服封裝。

## 實測結果

[摘要](M11_COMBINED.json)包含 499 份來源的清單摘要，另列相對 Harborlight 快照新增 5 份、修改 16 份的各檔摘要。這批修正尚未納入 Harborlight 原封包。測試期間兩組產品的模擬摘要不同，更新時請成組更換伺服器與客戶端。

1. 由 `b3d-island.exe` 以種子 42 產生 5,207 步燈塔任務，返港一次、領獎一次。兩位玩家從不同世界各自取得保險絲，再轉入同一世界。第 307 步確認兩人都符合上車條件。以此為共同檢查點，比對兩次競逐。
2. 對照組先送 Alice 的互動、再送 Bob 的互動。實驗組反向送達。兩組皆在第 308 步由 Alice 取得駕駛席。
3. 在實驗組專服保持運行、尚未派送下一步的期間，同時派出三組原生請求，與專服使用同一工作目錄。以 `island` 和 `inland` 為物理實例名稱，刻意與遊戲世界同名。三球速度由 3、1、2 變成 1、2、3 m/s，總動能 7 J。另一實例的異常增能 1/3 J 遭拒絕，狀態未換版。第三個實例平移並沿斜軸旋轉掃掠，第一次接觸角與預期的 π/2 一致，查詢未改寫物理狀態。
4. 並行中的 RTX 4060 D3D12 離屏校正通過，光度相對誤差最大 2.11 × 10⁻⁷ 以內，白爐各瓣及總量的絕對誤差最大 2.41 × 10⁻⁵ 以內。偵錯層錯誤數為零。三組請求前後的專服檢查點 SHA-256 完全相同。
5. 第 309 步 Alice 加速，Bob 在對照組送出反向油門，在實驗組選擇重試並回到檢查點。兩組車輛位置、速度、方向、角速度、控制狀態與駕駛相符。專服推進後再次查詢，碰撞及掃掠實例各自保持原摘要。

共 659 筆網路 CLI 請求與 15 筆物理、光學請求。這是以同一路徑和同一組二進位檔驗證狀態隔離及模組相容性，沒有測量即時幀率、異機傳輸或跨平台可重現性。背景光學校正不會載入當前玩家相機。

## 重現

先準備 [Windows 原生開發環境](M20_BOOTSTRAP.md)、可執行 D3D12 的實體裝置及偵錯層。從倉庫根目錄執行下列 PowerShell，選擇全新的短路徑。完整 [CLI 測試程式](../../scripts/m11_combined.py) 會啟動本機迴圈連線、先製作單機行動紀錄，再用不同原生程序重放。不得使用 Python 的 `-O` 停用斷言。

```powershell
& ./scripts/build_m6.ps1 -EnvironmentOnly
$build = '.runtime/combined-check/build'
cmake -S game -B $build -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF -DB3D_PORTABLE_RELEASE=ON -DB3D_MODULES=ON -DB3D_MODULE_LIST=all -DB3D_RENDER=ON -DB3D_ADVANCED_DXR=ON
if ($LASTEXITCODE) { throw 'configure failed' }
cmake --build $build --target b3d-game b3d-island --parallel 2
if ($LASTEXITCODE) { throw 'build failed' }
python -B -X utf8 scripts/m11_combined.py --build $build --output .runtime/combined-check/run
if ($LASTEXITCODE) { throw 'integration failed' }
```

輸出目錄必須尚未存在。`report.json` 保留摘要，`base`、`control`、`retry` 下的 `commands.json` 保留各網路請求與回覆，`retry/probe` 保留物理及光學封包。每次執行會重新產生請求及連線識別碼，應比對判定結果，不要求原始日誌逐位元相同。
