# M11-A01、A02　D3D12 光度、白爐及界面校正

[逐列讀值](M11_OPTICS_GPU.json)記錄 Windows x64、RTX 4060、驅動 32.0.16.1047 的本機開發版實測。這次使用獨立編譯的 `b3d-game.exe`，不代表 Harborlight 原封包或 Linux 的執行結果。其他驗收見[方向光陰影](M11_SHADOW_GPU.md)及[光照總覽](M11_START.md)。

## 從 CLI 重現

在 Windows 使用[建置指南](M11_START.md)的 `lighting` 與 `render` 模組。下列 PowerShell 假定已有工作空間，`$ws` 指向該目錄。偵錯層需要 Windows Graphics Tools。未安裝時可省略 `--debug true`，此時 `validation_errors` 為 `null`。

```powershell
python -B -m b3d schema game lighting validate --json
python -B -m b3d game lighting validate --workspace $ws --fixtures '["photometry","furnace","shadow"]' --optics-backend d3d12 --debug true --json
```

預設 `optics_backend=cpu` 保留原有流程。選擇 `d3d12` 後，可用 `--adapter-id` 指定 GPU，硬體或模組不符會回 `CAPABILITY_UNAVAILABLE`。僅有 `exposure` 的請求不支援 GPU 校正。光度及白爐共用同一校正組，只選其中一項也會取得兩組讀值。每個 `measurements.A01.rows`、`A02.rows`、`A02.controls`、`A02.interfaces` 項目下的 `gpu` 是實際讀回值。各組 `passed` 同時要求 CPU 與 GPU 通過。GPU 設備、偵錯、提交次數及 shader 摘要見 `measurements.optics_gpu`。

下列[逐列核對](../../scripts/check_m11_optics_gpu.py)會建立獨立測試目錄，另測未指定單位、正強度黑色和指定不存在的 GPU。第二道[畫面測試](../../scripts/check_m11_cluster.py)核對實際分群著色及獨立像素查詢。

```powershell
$exe = '.runtime/game/build/b3d-game.exe'
python -B scripts/check_m11_optics_gpu.py --exe $exe --debug
python -B scripts/check_m11_cluster.py --exe $exe --debug
```

## 光度

CPU 先用正式的 `photometry` 將光源色度按線性 RGB 的 Y 正規化，檢查光度單位及輸入範圍。D3D12 取用光源 RGB、距離、角度、反照率，透過正式分群光照共用的 `incident` 計算入射因子。均勻圓盤與接收面平行，半徑等於距離，沿軸對稱積分 1,024 個等面積環，包含光源端餘弦。灰卡使用無鏡面的 Lambert 校正器。從 GPU 讀回照度及灰卡亮度的線性 RGB 後，CPU 依規格換算 Y。過程不套曝光或色調映射。

| 測例 | 目標照度 | 白光實測 lx |
|---|---|---|
| 100 cd 點光，正對 1、2、4 m | 100、25、6.25 lx | 100、25、6.25 |
| 同上，60° | 50、12.5、3.125 lx | 50、12.5、3.125 |
| 100 lx 方向光，1、2 m | 各 100 lx | 100、100 |
| 100 cd/m² 圓盤，1、2 m | 各 50π lx | 157.079620、157.079620 |

白光、等強度紅光各配 18% 與 50% 灰卡共 40 列，照度與灰卡亮度最大相對誤差 2.103 × 10⁻⁷ 以下，門檻 1%。另檢查各 RGB 通道。未指定單位回 `INVALID_ARGUMENT`，正強度黑色回 `LIGHTING_INVALID`。校正的圓盤積分不會把正式逐像素面光或天空光切換至 GPU。

## 均勻白環境與單界面

GPU 在入射方向上使用 128 × 128 點積分，呼叫與正式分群著色相同的 `evalSurface`、Smith 遮蔽與分離 Fresnel 能量表，分別讀回鏡面、漫反射和未拆分的總量。基色為線性 RGB (0, 0.5, 1)。CPU 參考在半向量域獨立雙精度積分，從 64 階加密到 128 階，不查正式能量表。GPU 取得積分節點與權重、材質及角度，沒有上傳目標數值。

| 項目 | 本機量測 | 門檻 |
|---|---|---|
| 參考加密最大變動 | 1.057 × 10⁻⁷ 以下 | ≤ 0.0005 |
| 27 組逐通道最大反射 | 0.9883041 以下 | ≤ 1.005 |
| 各瓣與總量最大絕對差 | 0.00002410 以下 | ≤ 0.005 |
| 純 Lambert 與理想鏡面控制 | 3 + 3 組通過 | ≤ 0.005 |
| 1 到 1.5 正入射反射、透射功率 | 0.040000003、0.959999979 | 距 0.04、0.96 各 ≤ 0.0001 |
| 折射方向最大誤差 | 0.0000082° 以下 | ≤ 0.01° |

玻璃側 40° 時有透射，透射角約 74.61856°。43° 時全反射，透射功率與方向向量皆為零。控制項及單界面使用獨立 GPU 校正器。多次折射路徑另見 [M16](M16.md)。

## 整合範圍

真實工作空間 CLI 一次選取光度、白爐、陰影，三項均通過。A01 與 A02 完整數值和原生逐列測試相同。另在五個正式擷取案例以線性浮點附件逐像素比較 CPU 和 GPU，涵蓋 17 × 19、65 × 37 與 193 × 173，最大通道絕對差 0.00000763 以下，維持既有 `rel_tol=1e-4`、`abs_tol=1e-6` 條件。偵錯層回報零錯誤。這些小畫面不能證明 G1 的 1080p 效能。

原始測試目錄為 `.runtime/m11/optics-run1/`、`.runtime/m11/optics-lit1/`，工作空間回覆為 `.runtime/m11/gpu-candidate/cli-result.json`。引擎 SHA-256 為 `329465c8a189687ba9348b890084f54f5bc196db731a18ad604f5ba13ccca253`。本頁逐列資料與測試目錄的 `optics.json` 位元組相同。
