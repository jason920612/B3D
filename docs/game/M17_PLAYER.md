# M17 雨天碼頭與燈塔

在原生玩家執行 `--capabilities`。若 `dock.compiled` 為 true，可用 `--dock` 在雨天遊玩碼頭支線。需同時編入 play 與 effects。舊版玩家及未指定 `--dock` 的一般燈塔任務沿用原來的規則。

## 操作

以下使用 PowerShell 及已解開的 Windows 玩家。Linux 以 `./b3d-player` 代替，存檔與記錄放在使用者專屬的本機目錄。請為每次錄製使用新名稱。

```powershell
.\b3d-player.exe --dock --dock-view split
.\b3d-player.exe --headless --dock --dock-measure --trace rainy.jsonl
.\b3d-player.exe --replay rainy.jsonl --dock-view split --particles 0 --capture rain.bmp --capture-tick 30 --dock-record opening
.\b3d-player.exe --headless --dock --ticks 263 --save after-break.json
.\b3d-player.exe --headless --load after-break.json --dock-audit --trace resumed.jsonl
```

先與守塔人交談，再走到倉庫南側的木柵前。靠近木柵會觸發 10 J 的固定載荷。穿過破口後沿木柵與倉庫之間的走道往北，開倉門取保險絲。靠近帆布、護舷與浮標，等浮標上升後再上車完成燈塔任務。倉內帆布可能遮住部分保險絲，可用副鏡頭與互動提示定位。此支線只變更自動玩家的行走策略，不強制手動遊玩者完成浮標事件才可開車。

第四行刻意在任務完成前停止。退出碼 1 且 `policy.reason=tick_budget` 表示用完步數，確認 `saved=true` 再載入。讀檔和重播已含初始環境，不需再傳 `--dock`。

| 選項 | 行為 |
|---|---|
| `--dock-view player`、`side`、`split` | 預設是玩家鏡頭。側視依進度觀察守塔人、破口、浮標及車輛。分割模式將相同模擬步的側視畫面按 4×4 區塊平均，縮至四分之一寬顯示在右上角。模擬只推進一次。 |
| `--dock-visuals off` | 省略近景展示旗與守塔人轉頭、導引髮束。舊碼頭系統與關卡仍推進。 |
| `--particles 0` | 將破裂粉塵的獨立額度降至零，`dock.dust.culled_total` 記錄裁切數。範圍 0–65,536，預設 512。 |
| `--dock-slots 3` | 額度不足以求解四個權威系統，回傳 `RESOURCE_EXHAUSTED`，不發布新存檔。範圍 0–64，預設 64。 |
| `--dock-measure` | 每步在追蹤記錄的 `observation.dock.duration_us` 附加各系統的微秒成本，不計入玩法摘要。 |
| `--dock-audit` | 在另一份狀態副本核對碼頭各系統的輸出、事件及粒子餘額。兩次使用同一求解器，不能證明不同演算法相符。 |
| `--capture-tick N` | 與 `--capture` 合用，保存實際繪出的第一個不早於 N 的遊戲畫面。報告會列實際步數。 |
| `--dock-record 目錄` | 保存開場前 600 步的實際 HUD 畫面，以觀測步數命名為 BMP，每四步區間至多一張，若繪製到指定的最後一步則額外保留該幀。完整輸入與每步判定由 `--trace` 記錄。 |
| `--dock-record-through N` | 指定最晚錄影步數，需搭配錄影目錄，接受 1–36,000。請先確認上層目錄存在，指定的子目錄必須為新名稱。執行前按 960×540、每像素四位元組及目錄餘量預檢磁碟空間。錄到第 5,602 步，約需 2.91 GB。 |

## 模擬邊界

遊戲的固定步長為 1/60 秒。木柵碰撞殼與畫面取自同一組破裂資料，破口是預切幾何。倉庫帆布、護舷與液槽按角色到達位置觸發既有權威模型。雨中的近景展示旗使用 7×5 個解算節點和五個固定點；32 根導引髮束各長 0.3 m、分六段。旗與髮束共用當步的陣風樣本。守塔人於前 30 步轉頭 90°，第 45 步切遠，第 75 步切近。切換步由同一份先前狀態額外求解保持原層級的對照，量測等時刻髮尖偏差。

近景展示物、畫面、計時資料及預算不參與權威摘要。髮束與旗布未保存在舊進度時，啟用裝飾會重建最近的動態，沒有保證重建後的裝飾與先前逐位元相同。權威系統仍需從存檔精確接續。

## 重驗

可從專案根目錄以[整合腳本](../../scripts/m17_player.py)對指定的原生玩家執行。Windows 版的完整測試會保存 BMP。另行執行[影片工具](../../scripts/m17_player_film.py)需要可執行 ffmpeg 與 ffprobe。工具只使用原生玩家已經繪製好的遊戲畫面，按模擬時刻保留前一個觀測影格，不擷取桌面或聲音。MP4 的 60 Hz 時間軸不代表遊戲渲染速度。

```powershell
python -B scripts/m17_player.py --exe $player --out .runtime/m17/rain-check --backend d3d12
python -B scripts/m17_player_film.py .runtime/m17/rain-check/film .runtime/m17/rain-check/opening.mp4 --end-tick 600
```

需要錄完全程時，對整合腳本增加 `--full-record`，它會以無視窗基準局的實際步數指定 `--dock-record-through`，並核對最後一張影格的步數。在影片工具以同一數值指定 `--end-tick`，這個值必須以原生玩家輸出的實際畫面為準。

## Breakwater 原封玩家驗收

本機候選版本 `0816f1cf73d906201f0101b6bfb90083d90dbf819adab253546630b16a751147` 的兩個玩家均由封裝解壓後直接執行。驗收後核對 Windows 64 個與 Linux 62 個清單檔案，皆與存檔相符。[逐項摘要](M17_BREAKWATER.json) 保留封裝、執行檔、重播、截圖及影片的摘要值。三次測試共執行 37 條玩家命令。

| 環境 | 步數 | 主副鏡頭畫面對數 | 內縮圖比對相符／抽查 |
|---|---:|---:|---:|
| Windows D3D12 | 5,602 | 3,152 | 16,478／16,478 |
| WSL Linux software | 5,602 | 3,253 | 13,698／13,698 |
| WSL Linux Vulkan，Mesa llvmpipe | 120 | 56 | 13,698／13,698 |

兩次全程驗收的碼頭六階段步數及最終權威摘要一致。各自核對無視窗基準、關閉展示物、斷裂後重開及雙視角重播。重開自第 263 步起再驗證 5,339 步。雙視角各自裁去 12 粒粉塵，另一程序因槽位不足拒絕執行，未寫入存檔。Linux Vulkan 僅驗證開場，使用 CPU 驅動。這次未檢查跨實機連線或 Linux 實體 GPU。

Windows 的 `.runtime/m20/breakwater/dock-windows/rainy.mp4` 由玩家自身的 1,402 張畫面依步數保留顯示時間，起訖步為 1 和 5,602。完整解碼得到 960×540、60 Hz、5,602 幀、93.37 秒的無聲影片，SHA-256 為 `56b47e09bfb08139560b6e0e4b4c2a676e3910bd1ae2123f153b8c1ea6382d50`。同目錄的 `rainy.json` 記錄來源畫面。可使用新目錄重跑，末步以該次結果為準。

```powershell
python -B scripts/m17_player.py --exe $player --out .runtime/m17/new-dock-window --backend d3d12 --full-record
python -B scripts/m17_player_film.py .runtime/m17/new-dock-window/film .runtime/m17/new-dock-window/rainy.mp4 --end-tick 5602
```

保留原始封裝與三份驗收目錄 `dock-windows`、`dock-linux`、`dock-linux-vulkan` 時，可用[核對腳本](../../scripts/m17_player_report.py) 重新比對本次摘要。重跑產生的呈現幀數及記憶體峰值會隨排程變動。

```powershell
python -B scripts/m17_player_report.py .runtime/m20/breakwater --index-sha256 7aae172ad5aca28e1a286e57de5a90b51c22a7d0bd92da0ce3af112323d16879 --output docs/game/M17_BREAKWATER.json
```

## Windows 整合開發測試

在 Windows D3D12 上，將同一個開場步的側視畫面與雙鏡頭內縮圖比對。略過 HUD 及外框後，16,478 個取樣均與 4×4 色彩平均結果相同。以下為開發版測試目錄 `.runtime/m17/dock-full2/` 的結果，當時錄影長度尚固定為開場 600 步。

| 項目 | 結果 |
|---|---|
| 路線 | 第 92 步接任務，第 262 步木柵斷裂，第 282 步穿過破口。第 394、425、455、516 步依次觸發帆布、護舷、注水及浮標上升。第 517 步上車，第 5,602 步返港，領取獎勵一次。 |
| 斷裂後重開 | 第 263 步存檔，重開時啟用 `--dock-audit`。剩下的 5,339 步狀態與事件一致。 |
| 視角與額度 | 無視窗、關閉髮束和展示旗、雙視角重播的權威摘要一致。雙相機各畫 2,765 幀，粉塵額度為零時裁切 12 粒。另一程序只提供三個權威槽位，第一步被拒，未寫入存檔。 |
| 展示物 | 髮根誤差及層級切換尖端偏移都是 0 m，最大相對伸長約 7.02 × 10⁻¹⁴。 |
| 錄影 | 前 600 步共 149 張實拍 BMP。以實際步數保留影像產生 960×540 無聲影片，解碼核對 600 幀、10 秒。 |

報告 `report.json` 的 SHA-256 為 `057ce9c16ab5352364a34df694545657d32e8e6d44d59acbf9f2baced51a584b`，內含逐域耗時分位數。各次命令中最大的單程序峰值工作集為 100,864,000 位元組，包含繪圖與其他子系統。新增的錄影上限和末幀保留功能另以 14 步重播核對，第 13 和 14 步都有實拍影格，既有目錄、過大步數和未指定目錄皆拒絕。此為開發機驗收，不作指定硬體效能保證。
