# M16-A04 雙室光照探針覆蓋驗收

## Harborlight 原封編輯器

在 Harborlight 本機預覽 `6206af89` 的 Windows x64 與同機 WSL2 Ubuntu x64 各自解開原封編輯器，直接執行包內 `.runtime/game/build/b3d-game.exe`。Linux 同名程式為原生 ELF。兩次皆先以固定索引核對壓縮包及實際解壓內容，從新目錄執行，最後再核對原封包和解壓樹。測試使用外部 Python 驗收腳本，不需重新編譯或複製宿主。這次涵蓋原生 CPU 光學路徑，未涵蓋編輯器面板、即時 GPU 或異機測試。

[兩平台量測摘要](M16_HARBORLIGHT.json)記錄各自的編輯器包、執行檔、鏡面影像及逐幀報告摘要。兩端均重算離線參考，分別測三種設定，每種連續 360 幀。開門末 30 幀最差誤差依序為 9.83%、10.64%、9.48%，兩端比值最大絕對差 4.17 × 10⁻¹⁷ 以下。各組首次連續十幀達標的起點均為開門後第 71、50、48 幀，兩段關門末 30 幀的 p95/B 皆為零。鏡面影像摘要和探針跨界滾動位置一致。兩個平台的 A05 並行原生及低解析度重建兩幀後殘差 p95 均為零。

取得同版八包後，在各平台的倉庫根目錄執行[原封驗收腳本](../../scripts/m16_editor_probes.py)。輸出需使用全新目錄，Linux 選在原生檔案系統以保留執行權限。原始資料與私人路徑留在輸出目錄，`summary.json` 是該平台的精簡量測。

```powershell
python -B scripts/m16_editor_probes.py --index .runtime/m20/harborlight/packages/index.json --index-sha256 36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d --output .runtime/m16/harborlight-win
```

```bash
python3 -B scripts/m16_editor_probes.py --index .runtime/m20/harborlight/packages/index.json --index-sha256 36a61ec369079b4786113e540f32a492d065f0f6548586fc347126d1424e1c9d --output "$HOME/.b3d-m16-harborlight"
```

## 隔離候選

本輪在 Windows x64 以 [Foundry 快照](M20_FOUNDRY_SOURCE.json) 建立隔離原始碼目錄，只改動 `game/advanced/temporal.cpp`，用 MSVC Release 重編 `advanced` 無視窗宿主。受測檔案的 SHA-256 為 `4dded5340e5e4116050752002e6688d0aae5c6b9ec4015f305be47e3e16bf8af`。這是 CPU 光學 BVH 的小圖量測，舊版封裝不含本次修正。G2 的即時效能、其他場景的誤差與相機連續運動時的畫質仍待驗收。

## 問題與修正

[舊版實測](M16_TEMPORAL.md)中，雙室的相機在 x = 2.05 m。跟隨網格的細層最遠中心位於 x = 3.375 m。東牆 x = 4.05 m 只剩 10% 的三線性插值覆蓋，原演算法仍將該層歸一成全部貢獻。粗層西端在 x = −2.25 m，對 x = −4.05 m 的亮室西牆沒有覆蓋，間接反射的估計也會受影響。

第一版只在細層最外一格按剩餘幾何覆蓋混入粗層。兩層各自檢查法線、距離矩及可見性，不會將被遮擋的探針視為有效。用原版收斂參考重播 360 幀後，三組設定的誤差都上升，因此沒有只採用這項調整。

最終候選保留外圈混合，再讓粗層保留遠處的光傳遞範圍。跟隨模式下細層中心仍隨相機逐格移動。每軸至少有四個探針時，粗層先以 `origin` 對齊，保留相機到外圈中心至少一個粗格間距，超過內圈才向外整格平移。每軸六點、間距 1.5 m 時，距中心 2.25 m 內都保留該軸的粗層位置。另將位置及間距不變的探針估計累積權重上限從 24 提到 36，以降低取樣波動。關閉螢幕歷史時，探針仍按原有多次反射機制使用上一代資料。場景切換仍重置舊世代。這次量測驗證組合效果，未分離粗層定位與累積權重各自的改進幅度。

## 同設定比較

使用[原驗收腳本](../../scripts/m16_temporal.py)，每組 432 個探針、每探針 32 條射線。每段 120 幀，依序關門、開門、關門。下表是開門末 30 幀的最差相對亮度誤差，門檻 15%。最後一欄以開門當幀為第 0 幀，時間按模擬 60 Hz 換算。

| 設定 | 原版 | 第一版僅混合 | 最終候選 | 首次連續十幀達標起點 |
|---|---:|---:|---:|---:|
| 固定、開歷史 | 14.56% | 16.74% | 9.83% | 71 幀，1,183 ms |
| 固定、關歷史 | 16.17% | 18.55% | 10.64% | 50 幀，833 ms |
| 跟隨、開歷史 | 21.59% | 28.12% | 9.48% | 48 幀，800 ms |

最終候選重新計算離線參考。開門參考使用每像素 1,024 至 2,048 樣本、深度 16 至 32，95% 半寬 0.004357、樣本差 0.000669、深度差 0.000416。兩次關門末 30 幀三組的 p95/B 與超標面積都為零。鏡面中央命中畫外標記。A05 的 32×24 原生與 16×12 輸入重建兩幀後殘差 p95 都為零。各組的接縫峰值、8×8 區塊均值、RGB 誤差、可執行檔與結果摘要見[量測資料](M16_PROBES.json)。

## 重現

在含上述候選程式的工作樹執行。原腳本 A04 的總判定只檢查固定開歷史，因此再用[補充檢查](../../scripts/m16_probe_scroll.py)逐組核對三段末 30 幀、射線數及收斂狀態，另測兩種定位模式在 Y 軸正負方向跨界及返回原點的位置。補充定位測試使用 4 條射線，不參與上方亮度比較。

```powershell
$build = '.runtime/m16/probe-rebuild'
& ./scripts/build_game.ps1 -Modules advanced -Headless -Target b3d-game -Jobs 1 -BuildDir $build
$exe = "$build/b3d-game.exe"
$log = python -B scripts/m16_temporal.py --exe $exe --full
if ($LASTEXITCODE) { throw 'temporal validation failed' }
python -B scripts/m16_probe_scroll.py (Join-Path $log[0] 'results.json') --exe $exe
```

本機原始檔在 `.runtime/m16/follow-a04/`。第一版輸出在 `outer-1v4b4x3r/`，最終候選輸出在 `.runtime/m16/temporal-hiu_ns1v/results.json`。本次未改動原驗收腳本、光源、路徑、場景、樣本數或誤差門檻。
